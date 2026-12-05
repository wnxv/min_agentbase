"""文件操作工具，供 agent.py 的 function calling 调用。

安全措施：
- delete_file 只删普通文件，不删目录，不会递归。
- 读、写都有大小上限，二进制文件不读。
"""
import fnmatch
import functools
import logging
import os
from atools.cmdtools import record_observation as record 
logger = logging.getLogger(__name__)       #ai加的

ROOT = os.path.realpath(
    os.environ.get('AGENT_WORKSPACE')
    or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

MAX_READ_BYTES = 200 * 1024
MAX_WRITE_BYTES = 1024 * 1024
MAX_LIST_ENTRIES = 200
MAX_SEARCH_RESULTS = 100

# 只用于搜索时剪枝，避免 os.walk 扫进 .venv 这类超大目录；
# 不影响直接读/写这些路径（路径本身不再做拦截）
SKIP_DIRS = {'.git', '.venv', '__pycache__', 'node_modules'}


class ToolError(Exception):
    """工具自己的异常，最终会被转成一段文字返回给模型。"""


def _guard(func):
    """把异常变成模型看得懂的字符串，绝不让它把整个对话打断。"""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ToolError as exc:
            return f'错误：{exc}'
        except OSError as exc:
            return f'错误：{exc}'
        except (TypeError, ValueError) as exc:
            return f'错误：参数不正确（{exc}）'
    return wrapper


def _resolve(path):
    """把用户给的路径变成绝对路径。"""
    raw = str(path or '.').strip() or '.'
    target = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(ROOT, raw))

    # root_norm = os.path.normcase(ROOT)
    # target_norm = os.path.normcase(target)
    # if target_norm != root_norm and not target_norm.startswith(root_norm + os.sep):
    #     raise ToolError(f'路径越界：{path} 不在工作目录 {ROOT} 内')

    # rel = os.path.relpath(target, ROOT)
    # for part in rel.split(os.sep):
    #     if part.lower() in PROTECTED:
    #         raise ToolError(f'{part} 是受保护的文件/目录，不允许操作')
    return target


def _rel(path):
    try:
        return os.path.relpath(path, ROOT).replace(os.sep, '/')
    except ValueError:                    # Windows 跨盘符
        return path.replace(os.sep, '/')


@_guard
def list_files(path='.', pattern='*'):
    """列出目录内容。"""
    target = _resolve(path)
    if not os.path.isdir(target):
        raise ToolError(f'不是目录：{_rel(target)}')

    rows = []
    for name in sorted(os.listdir(target)):
        if not fnmatch.fnmatch(name, pattern or '*'):
            continue
        full = os.path.join(target, name)
        if os.path.isdir(full):
            rows.append(f'[目录] {name}/')
        else:
            try:
                size = os.path.getsize(full)
            except OSError:
                size = -1
            rows.append(f'[文件] {name}  {size} 字节')
        if len(rows) >= MAX_LIST_ENTRIES:
            rows.append(f'…（已截断，只显示前 {MAX_LIST_ENTRIES} 项）')
            break

    if not rows:
        return f'{_rel(target)} 下没有匹配 {pattern} 的内容'
    return f'{_rel(target)} 共 {len(rows)} 项：\n' + '\n'.join(rows)


@_guard
def search_files(pattern, path='.'):
    """按文件名递归搜索，pattern 支持 * 和 ? 通配符。"""
    target = _resolve(path)
    if not os.path.isdir(target):
        raise ToolError(f'不是目录：{_rel(target)}')

    hits = []
    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in SKIP_DIRS)
        for name in sorted(dirnames) + sorted(filenames):
            if fnmatch.fnmatch(name, pattern):
                hits.append(_rel(os.path.join(dirpath, name)))
                if len(hits) >= MAX_SEARCH_RESULTS:
                    hits.append(f'…（已截断，只显示前 {MAX_SEARCH_RESULTS} 个）')
                    return f'匹配 {pattern} 的结果：\n' + '\n'.join(hits)

    if not hits:
        return f'没找到匹配 {pattern} 的文件'
    return f'匹配 {pattern} 的结果：\n' + '\n'.join(hits)


@_guard
def read_file(path, start=1, end=None):
    """读取文本文件，带行号，可指定行范围。"""
    target = _resolve(path)
    if not os.path.exists(target):
        raise ToolError(f'文件不存在：{_rel(target)}')
    # if not os.path.isfile(target):
    #     raise ToolError(f'不是普通文件：{_rel(target)}')

    size = os.path.getsize(target)
    if size > MAX_READ_BYTES:
        raise ToolError(f'文件太大（{size} 字节），超过 {MAX_READ_BYTES} 字节上限')

    with open(target, 'rb') as f:
        data = f.read()
    if b'\x00' in data:
        raise ToolError('看起来是二进制文件，不读取')

    lines = data.decode('utf-8', errors='replace').splitlines()
    total = len(lines)
    first = max(1, int(start or 1))
    last = min(int(end) if end else total, total)
    chunk = lines[first - 1:last]

    header = f'{_rel(target)} 第 {first}-{last} 行 / 共 {total} 行'
    if not chunk:
        return header + '\n（该范围内没有内容）'
    body = '\n'.join(f'{i:>4}| {line}' for i, line in enumerate(chunk, first))
    record(target)
    return header + '\n' + body


@_guard
def write_file(path, content, mode='overwrite'):
    """创建或修改文件；mode=append 时追加到末尾。"""
    if len(content.encode('utf-8')) > MAX_WRITE_BYTES:
        raise ToolError(f'内容太大，超过 {MAX_WRITE_BYTES} 字节上限')

    target = _resolve(path)
    if os.path.isdir(target):
        raise ToolError(f'这是个目录，不能写入：{_rel(target)}')

    os.makedirs(os.path.dirname(target) or ROOT, exist_ok=True)
    action = 'append' if mode == 'append' else 'overwrite'
    with open(target, 'a' if action == 'append' else 'w', encoding='utf-8', newline='') as f:
        f.write(content)

    logger.warning('%s %s（%d 字符）', action, _rel(target), len(content))
    return f'已{("追加到" if action == "append" else "写入")} {_rel(target)}，当前 {os.path.getsize(target)} 字节'


@_guard
def replace_in_file(path, old, new, replace_all=False):
    """把文件里的某段文本替换掉；默认要求 old 只出现一次。"""
    if not old:
        raise ToolError('old 不能为空')

    target = _resolve(path)
    if not os.path.isfile(target):
        raise ToolError(f'文件不存在：{_rel(target)}')

    with open(target, 'r', encoding='utf-8', errors='replace') as f:
        text = f.read()

    hits = text.count(old)
    if hits == 0:
        raise ToolError('没找到要替换的原文，请先 read_file 确认内容')
    if hits > 1 and not replace_all:
        raise ToolError(f'原文出现了 {hits} 次，容易改错；如需全部替换请传 replace_all=true')

    updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
    if len(updated.encode('utf-8')) > MAX_WRITE_BYTES:
        raise ToolError(f'替换后文件超过 {MAX_WRITE_BYTES} 字节上限')

    with open(target, 'w', encoding='utf-8', newline='') as f:
        f.write(updated)

    logger.warning('replace_in_file %s（%d 处）', _rel(target), hits if replace_all else 1)
    return f'已在 {_rel(target)} 中替换 {hits if replace_all else 1} 处'


@_guard
def delete_file(path):
    """删除单个文件（不删目录、不递归）。"""
    target = _resolve(path)
    if os.path.isdir(target):
        raise ToolError(f'这是目录，不删除目录：{_rel(target)}')
    if not os.path.isfile(target):
        raise ToolError(f'文件不存在：{_rel(target)}')

    size = os.path.getsize(target)
    os.remove(target)
    logger.warning('delete_file %s（%d 字节）', _rel(target), size)
    return f'已删除 {_rel(target)}（{size} 字节）'

@_guard
def create_folder(path, mode=0o777, exist_ok=True, verbose=False):
    """在工作区内创建目录（含父目录），返回给模型看的结果文字。"""
    if path is None or str(path).strip() == "":
        raise ToolError('路径不能为空')

    target = _resolve(path)

    if os.path.isdir(target):
        if not exist_ok:
            raise ToolError(f'目录已存在：{_rel(target)}')
        return f'该文件夹已存在：{_rel(target)}'

    if os.path.exists(target):
        raise ToolError(f'同名文件已存在，无法创建目录：{_rel(target)}')

    os.makedirs(target, mode=mode, exist_ok=exist_ok)

    if verbose:
        print(f'[create_folder] 已就绪：{_rel(target)}')
    return f'目录已添加：{_rel(target)}'

FILE_TOOLS = {
    'list_files': list_files,
    'search_files': search_files,
    'read_file': read_file,
    'write_file': write_file,
    'replace_in_file': replace_in_file,
    'delete_file': delete_file,
    'create_folder':create_folder
}

FILE_TOOLS_SCHEMA = [
    {
        'type': 'function',
        'function': {
            'name': 'list_files',
            'description': '列出目录下的文件和子目录。path 相对项目根目录，pattern 支持通配符（如 *.py）',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '目录路径，默认当前目录 .'},
                    'pattern': {'type': 'string', 'description': '文件名通配符，默认 *'},
                },
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'search_files',
            'description': '按文件名递归搜索文件或目录，pattern 支持 * 和 ? 通配符',
            'parameters': {
                'type': 'object',
                'properties': {
                    'pattern': {'type': 'string', 'description': '要匹配的文件名，如 *.py'},
                    'path': {'type':
                        'string',
                             'description': 
                        '只接受文件路径；可以是绝对路径（如 D:\\vscode\\notes.txt），相对路径按项目根目录解析'},
                },
                'required': ['pattern'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'read_file',
            'description': '读取文本文件内容，返回带行号的文本，可指定行范围',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '文件路径，相对项目根目录'},
                    'start': {'type': 'integer', 'description': '起始行号，从 1 开始，默认 1'},
                    'end': {'type': 'integer', 'description': '结束行号（含），默认到文件末尾'},
                },
                'required': ['path'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'write_file',
            'description': '创建或覆盖写入一个文本文件；mode=append 时追加到末尾。父目录不存在会自动创建',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '文件路径，相对项目根目录'},
                    'content': {'type': 'string', 'description': '要写入的完整内容'},
                    'mode': {
                        'type': 'string',
                        'enum': ['overwrite', 'append'],
                        'description': 'overwrite 覆盖（默认），append 追加',
                    },
                },
                'required': ['path', 'content'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'replace_in_file',
            'description': '把文件中的一段原文替换成新内容。原文必须唯一，否则需要 replace_all=true',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '文件路径，相对项目根目录'},
                    'old': {'type': 'string', 'description': '要被替换的原文，需与文件内容完全一致'},
                    'new': {'type': 'string', 'description': '替换成的新内容'},
                    'replace_all': {'type': 'boolean', 'description': '原文出现多次时是否全部替换，默认 false'},
                },
                'required': ['path', 'old', 'new'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'delete_file',
            'description': '删除单个文件。不能删除目录，不会递归删除',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '要删除的文件路径，相对项目根目录'},
                },
                'required': ['path'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'create_folder',
            'description': '创建文件夹，父目录不存在会自动逐级创建；已经存在时默认直接返回成功',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '要创建的文件夹路径，相对项目根目录，如 logs/2024'},
                    'exist_ok': {'type': 'boolean', 'description': '文件夹已存在时是否算成功，默认 true；false 则报错'},
                    'verbose': {'type': 'boolean', 'description': '是否打印创建结果，默认 false'},
                },
                'required': ['path'],
            },
        },
    },
]
