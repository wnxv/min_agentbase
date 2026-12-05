import functools
import logging
import os
import threading
import time

import ollama
from PIL import Image

logger = logging.getLogger(__name__)

# torch / diffusers 只在真正画图时才导入：这两个包加载要 5~10 秒，
# agent 启动时没必要为一个还没用到的工具等这么久。

MODEL = 'qwen3-vl:4b'

# num_ctx 只在这些档位里挑，避免每次请求换尺寸导致模型反复重载
CTX_LADDER = (4096, 8192, 12288, 16384, 24576, 32768)
TEMPLATE_TOKENS = 16        # BOS、角色标记等模板开销（实测 10~13，留点余量）
IMAGE_MARK_TOKENS = 4       # 每张图前后的 vision_start / vision_end 标记
TEXT_TOKENS_CJK = 0.6       # 中文实测约 2 字/token，取 0.6 作为偏保守的上界
TEXT_TOKENS_OTHER = 0.2     # 英文实测约 8 字符/token，同理取上界


def _image_tokens(path):
    """按分辨率估算单张图 token：32x32 像素一个 patch，不足约 1MP 会被放大到 1024 下限"""
    with Image.open(path) as im:
        w, h = im.size
    return max(1024, (w * h + 1023) // 1024) + IMAGE_MARK_TOKENS


def _text_tokens(text):
    cjk = sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')
    return int(cjk * TEXT_TOKENS_CJK + (len(text) - cjk) * TEXT_TOKENS_OTHER) + 1


def choose_num_ctx(image_path, text, reserve_output=2048, max_ctx=16384):
    """估算 prompt 长度 + 输出预留，返回落在档位上的 num_ctx。"""
    paths = [image_path] if isinstance(image_path, str) else list(image_path)
    prompt = TEMPLATE_TOKENS + sum(_image_tokens(p) for p in paths) + _text_tokens(text)
    need = prompt + reserve_output
    for ctx in CTX_LADDER:
        if ctx >= need:
            return min(ctx, max_ctx)
    return max_ctx


def identify_image(image_path: str | list[str], text: str):
    ctx = choose_num_ctx(image_path, text)
    images = [image_path] if isinstance(image_path, str) else list(image_path)
    resp = ollama.chat(
        model=MODEL,
        messages=[{
            'role': 'user',
            'content': text,
            'images': images,  #值是路径列表
        }],
        options={'num_ctx': ctx, 'num_predict': -1},
    )
    return resp.message.content  #思考过程在 resp.message.thinking



DEFAULT_MODEL_PATH = r"D:\System\.opencode\models\wai-v17\waiIllustriousSDXL_v170.safetensors"

DEFAULT_NEGATIVE_PROMPT = (
    "nsfw, lowres, bad anatomy, bad hands, text, error, missing fingers"
)

MIN_SIDE, MAX_SIDE = 256, 2048
DEFAULT_WIDTH, DEFAULT_HEIGHT = 768, 1024
SIZE_STEP = 8               # VAE 下采样 8 倍，宽高不是 8 的倍数会出黑边/错位
MAX_STEPS = 150
MAX_CFG = 20.0

ROOT = os.path.realpath(
    os.environ.get('AGENT_WORKSPACE')
    or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

# 出图默认落在这里（项目根目录下的 image/），相对路径都按它解析
IMAGE_DIR = os.path.join(ROOT, 'image')

# SDXL 单文件权重约 6.5G，重复加载既慢又费显存，按路径缓存一份管线
_PIPELINE_CACHE = {}
_PIPELINE_LOCK = threading.Lock()   # 一块显卡同一时间只跑一个任务


def _pick_device():
    import torch

    if torch.cuda.is_available():
        return 'cuda', torch.float16
    return 'cpu', torch.float32     # CPU 上 fp16 又慢又容易出坏图


def _optimize_pipeline(pipe, device):
    """按实际显存挑省显存策略。

    8G 级别的卡最大的坑是:权重常驻显存时,fp32 的 VAE 解码会超出显存,
    Windows 把多出来的部分挪到共享内存,速度直接慢十几倍。
    """
    import torch

    pipe.vae.enable_slicing()       # 分块解码 VAE
    pipe.vae.enable_tiling()        # 分块解码大图,显存峰值更低
    if device != 'cuda':
        return
    index = pipe.device.index or 0
    total_gb = torch.cuda.get_device_properties(index).total_memory / 1024 ** 3
    if total_gb < 10:
        try:
            # 需要 accelerate:每个模型用到时才搬到显卡,解码时显存已经空出来了
            pipe.enable_model_cpu_offload()
            return
        except Exception as exc:
            logger.warning('CPU 卸载不可用（%s），退化为注意力切分', exc)
    if total_gb < 12:
        pipe.enable_attention_slicing()     # 显存小的卡慢一点,但不容易爆


def _load_pipeline(model_path):
    """加载并缓存 SDXL 管线，同一个权重文件只从磁盘读一次。"""
    from diffusers import StableDiffusionXLPipeline

    key = os.path.realpath(model_path)
    pipe = _PIPELINE_CACHE.get(key)
    if pipe is not None:
        return pipe
    if not os.path.isfile(key):
        raise FileNotFoundError(f"模型文件不存在：{key}")

    device, dtype = _pick_device()
    logger.info("[1/3] 加载模型 %s（%s / %s）", key, device, dtype)
    pipe = StableDiffusionXLPipeline.from_single_file(
        key, torch_dtype=dtype, use_safetensors=True
    ).to(device)
    _optimize_pipeline(pipe, device)
    _PIPELINE_CACHE[key] = pipe
    return pipe


def _clamp_int(value, default, lo, hi):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(v, lo), hi)


def _snap_side(value, default):
    """宽高取整到 SIZE_STEP 的倍数，并夹在上下限之间。"""
    v = _clamp_int(value, default, MIN_SIDE, MAX_SIDE)
    return v - v % SIZE_STEP


def _output_path(output_filename):
    """相对路径按项目根的 image 目录解析，父目录不存在就建好。"""
    raw = str(output_filename or '').strip() or 'output.png'
    if not os.path.splitext(raw)[1]:
        raw += '.png'       # PIL 靠后缀决定保存格式，没有后缀会直接报错
    target = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(IMAGE_DIR, raw))
    os.makedirs(os.path.dirname(target) or IMAGE_DIR, exist_ok=True)
    return target


def generate_image(
    prompt: str,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    output_filename: str = "output.png",
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    steps: int = 28,
    cfg: float = 6.0,
    model_path: str = DEFAULT_MODEL_PATH,
    seed: int | None = None,
) -> str:
    """
    参数:
        prompt: 正向提示词（你想画什么）
        negative_prompt: 反向提示词（你不想画什么）
        output_filename: 保存的文件名，相对路径落在项目根的 image 目录下，父目录自动创建
        width, height: 图片宽高，自动取整到 8 的倍数并夹在 256~2048
        steps: 采样步数，1~150
        cfg: 提示词引导系数，0~20
        model_path: 模型文件的绝对路径，同一路径只会加载一次（之后走缓存）
        seed: 随机种子，给了就能复现同一张图，默认随机

    返回:
        成功：图片的绝对路径
        失败：以“错误：”开头的说明文字（不抛异常，方便直接给模型/接口用）
    """
    if not str(prompt or '').strip():
        return "错误：prompt 不能为空"

    try:
        import torch      # 延迟导入，见文件头注释
    except ImportError as exc:
        return f"错误：缺少依赖（{exc}），请先 pip install torch diffusers"

    w = _snap_side(width, DEFAULT_WIDTH)
    h = _snap_side(height, DEFAULT_HEIGHT)
    n_steps = _clamp_int(steps, 28, 1, MAX_STEPS)
    try:
        g = min(max(float(cfg), 0.0), MAX_CFG)
    except (TypeError, ValueError):
        g = 6.0

    try:
        target = _output_path(output_filename)
    except OSError as exc:
        return f"错误：输出路径不可用（{exc}）"

    started = time.perf_counter()
    try:
        with _PIPELINE_LOCK:
            pipe = _load_pipeline(model_path)
            logger.info("[2/3] 开始画图 %sx%s / %s 步", w, h, n_steps)
            extra = {}
            if seed is not None:
                # 生成器固定放 CPU：换了显卡或开了 CPU 卸载，同一个 seed 仍是同一张图
                extra['generator'] = torch.Generator('cpu').manual_seed(int(seed))
            image = pipe(
                prompt=prompt,
                negative_prompt=negative_prompt,
                width=w,
                height=h,
                num_inference_steps=n_steps,
                guidance_scale=g,
                **extra,
            ).images[0]

        logger.info("[3/3] 保存图片 %s", target)
        image.save(target)
        logger.info("✅ 完成，耗时 %.1fs", time.perf_counter() - started)
        return target

    except torch.cuda.OutOfMemoryError:
        # 显存爆了就丢掉缓存的管线，免得下次调用拿着半残的对象继续跑
        _PIPELINE_CACHE.pop(os.path.realpath(model_path), None)
        torch.cuda.empty_cache()
        return (f"错误：显存不足（{w}x{h}、{n_steps} 步）。"
                f"请把 width/height 调小（如 512x768）或减少 steps 后重试")
    except FileNotFoundError as exc:
        return f"错误：{exc}"
    except Exception as exc:
        logger.exception('生成图片失败')
        return f"错误：{type(exc).__name__}: {exc}"


def _guard(func):
    """把异常变成模型看得懂的字符串，别让一个工具把整轮对话打断。"""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (OSError, ValueError, TypeError) as exc:
            return f'错误：{exc}'
        except Exception as exc:      # ollama 连不上、显存异常之类
            logger.exception('%s 执行失败', func.__name__)
            return f'错误：{type(exc).__name__}: {exc}'
    return wrapper


VISUAL_TOOLS = {
    'identify_image': _guard(identify_image),
    'generate_image': _guard(generate_image),
}

VISUAL_TOOLS_SCHEMA = [
    {
        'type': 'function',
        'function': {
            'name': 'identify_image',
            'description': ('看图并回答问题（本地 qwen3-vl 模型）：描述画面、数人数、'
                            '读图里的文字、判断画面内容等'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'image_path': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': '一张或多张图片的绝对路径，如 ["D:/pics/a.png"]',
                    },
                    'text': {'type': 'string', 'description': '要问的问题，如「图中有几个人」'},
                },
                'required': ['image_path', 'text'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'generate_image',
            'description': ('按文字描述画一张图存到本地，返回图片的绝对路径；失败返回「错误：…」文案。'
                            '比较慢（首次要加载 6.5G 权重，一张图约 30~90 秒），不要连续调用。'
                            'prompt 用英文标签、逗号分隔，如 '
                            '"1girl, silver hair, red eyes, masterpiece, best quality"'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'prompt': {'type': 'string', 'description': '正向提示词：想画什么'},
                    'negative_prompt': {'type': 'string',
                                        'description': '反向提示词：不想出现什么，一般不用传'},
                    'output_filename': {
                        'type': 'string',
                        'description': '文件名或路径，相对路径落在项目根的 image 目录下，'
                                       '如 cat.png、2024/cat.png；父目录会自动创建',
                    },
                    'width': {'type': 'integer',
                              'description': '宽 256~2048，自动取整到 8 的倍数，默认 768'},
                    'height': {'type': 'integer',
                               'description': '高 256~2048，自动取整到 8 的倍数，默认 1024'},
                    'steps': {'type': 'integer',
                              'description': '采样步数 1~150，默认 28，越大越精细也越慢'},
                    'cfg': {'type': 'number', 'description': '提示词引导系数 0~20，默认 6'},
                    'seed': {'type': 'integer', 'description': '随机种子，传相同值可复现同一张图'},
                },
                'required': ['prompt'],
            },
        },
    },
]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')

    my_prompt = "1girl, solo, silver hair, red eyes, school uniform, looking at viewer, masterpiece, best quality"

    saved = generate_image(
        prompt=my_prompt,
        output_filename="test_girl.png",
        seed=1234,
    )

    if os.path.isfile(saved):
        print(f"这里: {saved}")
    else:
        print(saved)

# if __name__ == '__main__':
#     print(f'GPU可用：{torch.cuda.is_available()}, GPU型号：{torch.cuda.get_device_name(0)}')
#     #验证torch是否可用
#     img = r"D:\36809\OneDrive\Videos\Captures\鸣潮   2026_8_18 13_59_00.png"
#     t = time.time()
#     print(identify_image(img, '图中有几个人'))
#     e=time.time()
#     g=e-t
#     print(f'耗时 {g:.5f}s')
