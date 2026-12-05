# 项目功能与文件职责说明

本文记录「把本地命令行的对话程序改造成浏览器可访问的聊天程序」过程中，每个文件负责什么、原代码搬去了哪里、以及为什么这样拆。还有本人的内心话

---

## 0. 目录一览

```
min_agentbase/
├── .env                        # 密钥与模型配置（不进版本库）
├── .env.example                # 配置项清单（只有键名，不含真实值）
├── prompt.md                   # 系统提示词（人设），agent 启动时读它
├── requirements.txt            # 库依赖清单
├── Function.md                 # 本文
├── nostreamdb_original.py      # 【存档】改造前的原版，完全独立可运行
├── image/                      # generate_image 的默认出图目录（自动创建）
├── atools/                     # 【工具】一个文件一类，各自导出 TOOLS / TOOLS_SCHEMA
│   ├── __init__.py
│   ├── filetools.py            # 读写删查建目录
│   ├── cmdtools.py             # 执行 shell 命令（run_command）
│   ├── feeltools.py            # gettime
│   └── visualtools.py          # 看图（ollama）+ 画图（diffusers/SDXL）
└── nostream/                   # 【应用】
    ├── __init__.py
    ├── agent.py                # 【核心】对话逻辑 + 工具分发，可被任意程序调用
    ├── server.py               # 【Web】FastAPI 服务，把 agent 暴露成 HTTP 接口，ai写的
    ├── nostreamdb.py           # 【入口】命令行版，25 行的壳子
    ├── whale.db                # 早期 SQLite 存档，当前代码不读它
    └── static/
        ├── index.html          # 页面结构
        ├── style.css           # 样式
        └── app.js              # 交互逻辑
```

---

## 1. 起点：原来的 `nostreamdb.py`
（这是自己写的唉，好不容易琢磨透的）

原始文件一共63行：

| 原文件行 | 干的事 | 性质 |
|---|---|---|
| 1–34 | 建 `OpenAI` 客户端、`gettime` 工具、`TOOLS_SCHEMA`、`system_prompt`、`messages` | 一次性初始化 |
| 35–56 | `run()`：拼消息 → 请求 → 处理 `tool_calls` → `print` | 对话核心，但结果只会往终端打印 |
| 57–63 | `while True` + `input()` + `exit/quit` | 命令行外壳 |

浏览器要接进来，这两半的命运完全相反：

- **57–63 行必须整个作废** —— 浏览器里没有 `input()` / `print()`，这套交互无处安放；
- **35–56 行必须能被别的东西调用** —— 它现在只会 `print`，HTTP 服务读不到输出。

所以全部改动可以概括成一句话：

> 把 1–56 行搬进 `agent.py` 变成可调用的类，把 57–63 行搬进 `server.py` 换成 HTTP 接口，原文件名底下只留一个入口。

原版另外存了一份在项目根目录的 `nostreamdb_original.py`，**63 行内容一字未改**，`system_prompt` 与 `agent.py` 中的逐字符相等，可以直接 `python nostreamdb_original.py` 运行，不依赖任何新文件。

---

## 2. 各个 `.py` 的职能

### 2.1 `nostream/agent.py` ← 原文件的第 1~56 行

| 你原来写的 | 现在的位置 |
|---|---|
| 第 7 行 `load_dotenv(...)` | 改成先算出 `ROOT`（项目根）再读 `ROOT/.env`，目录怎么搬都不会读错 |
| 第 9–13 行 `examples=OpenAI(...)`、`model=...` | 搬进 `Agent.__init__()` |
| 第 16–18 行 `def gettime()` | 挪进 `atools/feeltools.py`，函数体一字未动 |
| 第 19–30 行 `TOOLS_SCHEMA` / `TOOLS` | 结构未动，改成四个工具模块的合并（见下） |
| 第 31–34 行 `system_prompt` / `messages` | 提示词文字搬到根目录 `prompt.md`，`messages` 挪成实例属性 |
| 第 35–56 行 `def run(text):` | 变成 `Agent.chat(text)`，流程与签名不变 |

它的唯一对外承诺是：**给一段文字，返回一段文字**。不再 `print`，因此命令行和网页可以共用同一份逻辑。

这里改了 5 个点，都是为了「别人能调用它」：

| 改动 | 为什么 |
|---|---|
| `messages` 全局变量 → `self.messages` | 全局变量改成实例属性，终端与网页不会串台，但两个网页会串台 |
| `print(f'deepu：{...}')` → `return resp.content` | Web 拿不到 stdout，只能拿返回值 |
| `print(f'current:...')` → `logger.info` | 同上，改成日志，服务端可见 |
| (这一条ai加的)抛异常前 `del self.messages[snapshot:]` 回滚 | 原代码先 `append` user 消息再请求，请求一失败，那条坏消息就永远留在历史里，之后每轮都报错 |


`TOOLS_SCHEMA` / `TOOLS` 现在是把四个工具模块并起来，原来那条 `gettime` 依旧排第一：

```python
from atools.filetools  import FILE_TOOLS,  FILE_TOOLS_SCHEMA
from atools.cmdtools   import CMD_TOOLS,   CMD_TOOLS_SCHEMA
from atools.feeltools  import FEEL_TOOLS,  FEEL_TOOLS_SCHEMA
from atools.visualtools import VISUAL_TOOLS, VISUAL_TOOLS_SCHEMA

TOOLS_SCHEMA = FEEL_TOOLS_SCHEMA + FILE_TOOLS_SCHEMA + CMD_TOOLS_SCHEMA + VISUAL_TOOLS_SCHEMA
TOOLS = FEEL_TOOLS | FILE_TOOLS | CMD_TOOLS | VISUAL_TOOLS
```

一共 11 个工具：`gettime` 1 个 + 文件 7 个 + `run_command` 1 个 + 视觉 2 个。
**加工具不用动 `chat()` 和 `_run_one()`**，只在这两个表达式里多一项。

#### 对话历史只在内存里

`Agent` 只把消息放在实例属性 `self.messages` 上，**不落盘**：进程重启、点「清空对话」、刷新页面后新建实例，历史都会从头开始。`system` 提示词来自根目录的 `prompt.md`（`PROMPT_FILE = ROOT/prompt.md`），模块导入时读一次；改人设要重启进程才生效。

**接口速查**

```python
from nostream.agent import Agent

deepu = Agent()                     # 每个实例一份独立历史，存在内存里
Res = deepu.chat('你好')            # 返回字符串；工具调用循环在其中完成
deepu.reset()                       # 清空历史，回到只剩 system 提示词
```

#### 工具分发：`_run_one()`

`chat()` 里每拿到一个 `call`，就交给 `_run_one(call)` 执行。它专门兜住**模型可能犯的错**，
避免一个坏参数把整轮对话打成 500：

| 检查 | 对应异常 | 返回给模型的话 |
|---|---|---|
| `TOOLS.get(name)` 取不到 | 原本会 `KeyError` | `错误：没有工具 'xxx'，可用：...` |
| `json.loads(arguments)` 失败 | `JSONDecodeError` | `错误：参数不是合法 JSON（...）` |
| 解析结果不是 dict | `TypeError` | `错误：参数必须是 JSON 对象，收到 list` |
| 参数名与形参不符 | 原本会 `TypeError` | `错误：xxx 不认识参数 ['y']，它接受 [...]` |

第四项用 `inspect.signature(func).parameters` 拿到函数的形参名，再与模型给的 `args` 键做差集：

```python
ok = set(inspect.signature(func).parameters)   # 形参名集合
extra = set(args) - ok                         # 模型多给的
if extra:
    return f'错误：{name} 不认识参数 {sorted(extra)}，它接受 {sorted(ok)}'
```

**为什么这个信息要返回给模型而不是直接抛异常？** 因为模型能读懂这句话并自我修正
（下一轮会换个参数名重试），而抛异常只会让这一轮整体失败、被外层 `del self.messages[number:]` 回滚。

### 2.2 `nostream/server.py` ← 原文件没有的，全新文件，ai加的web框架，不是很懂...

它做一件事：**把原来的 `run()` 从「终端里的函数」改造成「浏览器能访问的函数」**。

| 端点 | 作用 |
|---|---|
| `POST /api/chat` | 收 `{"message": "..."}`，调用 `agent.chat()`，返回 `{"reply": "..."}` |
| `POST /api/reset` | 清空对话（等价于原来的「重启程序」） |
| `GET /` | 托管 `static/` 目录，顺手把页面发出去，前后端同源，不需要 CORS |

两个看起来奇怪的写法，都是必要条件：

- **端点写成 `def` 而不是 `async def`**：项目使用的是 `OpenAI` 同步客户端，写成 `async def` 会阻塞整个事件循环，一个人提问全站卡死；写成 `def`，FastAPI 会自动丢到线程池执行。
- **加了 `threading.Lock()`**：因为当前不做会话隔离，所有请求共享同一个 `Agent` 实例，两个请求同时进来会把 `messages` 插成乱序。
- **顶部那 3 行 `sys.path` 引导**：重构后工具在 `atools/`、应用在 `nostream/`，两者都是包。`python nostream/server.py` 直接跑时项目根不在 `sys.path` 里，这 3 行把它补上；用 `-m nostream.server` 跑时 `__package__` 有值，这段自动跳过。

错误码约定：空消息返回 `400`，模型调用异常返回 `502` 并带上原因，前端据此显示提示而不是白屏。

### 2.3 `nostream/nostreamdb.py` ← 原文件的第 57~63 行

现在只剩 25 行，交互逻辑与原版一致，只是把 `run(text)` 换成 `deepu.chat(text)`，并且开头多了同样的 `sys.path` 引导 + `from nostream.agent import Agent`：

```python
# 原版
if __name__ == '__main__':
    while True:
        text = input('me：').strip()
        if text in ('exit', 'quit'):
            print('那再见~~~')
            break
        run(text)                    # 内部直接 print

# 现在
if __name__ == '__main__':
    deepu = Agent()                    # 新增：创建对话对象
    while True:
        text = input('me：').strip()
        if text in ('exit', 'quit'):
            print('那再见~~~')
            break
        if not text:
            continue                 
        try:
            Res = deepu.chat(text)   # 改为拿返回值
        except Exception as exc:
            print(f'出错了：{exc}')  # 新增：断网不再让整个程序崩掉
            continue
        print(f'deepu：{Res}')     # 在这里打印，观感与以前一致
```

### 2.4 `atools/filetools.py` —— 文件操作工具，嘿嘿，能看懂，也会用，但我可能写不出来

在函数区写了 7 个能真正动磁盘的函数：

| 函数 | 作用 | 类别 |
|---|---|---|
| `list_files(path=".", pattern="*")` | 列出目录内容（目录 / 文件 / 大小） | 查 |
| `search_files(pattern, path=".")` | 按文件名递归搜索，支持 `*` `?` | 查 |
| `read_file(path, start=1, end=None)` | 读文本，返回带行号的内容，可指定行范围 | 读 |
| `write_file(path, content, mode="overwrite")` | 新建 / 覆盖 / 追加（`mode="append"`） | 改 |
| `replace_in_file(path, old, new)` | 精确替换；原文不唯一时要求 `replace_all=true` | 改 |
| `delete_file(path)` | 删除单个文件 | 删 |
| `create_folder(path, exist_ok=True)` | 建目录，父目录一起建 | 建 |

**安全规则（防手滑）（现在被我注释掉了，也就是说现在的函数有点危险）**

- `delete_file` 只删普通文件，**不删目录、不递归**；
- 读上限 200 KB、写上上限 1 MB、目录最多列 200 项、搜索最多 100 条；含 `\x00` 的二进制文件不读；
- 每次写入 / 替换 / 删除都会用 `logger.warning` 记一笔，日志里能查到。

**想换个工作目录**：在 `.env` 里加 `AGENT_WORKSPACE=D:\some\dir`，工具就只在这个目录里活动（出图的 `image/` 也跟着它走）。

**怎么接进对话**：`agent.py` 里只加了几行合并逻辑，其它流程完全不变：

```python
TOOLS_SCHEMA = FEEL_TOOLS_SCHEMA + FILE_TOOLS_SCHEMA + CMD_TOOLS_SCHEMA + VISUAL_TOOLS_SCHEMA
TOOLS = FEEL_TOOLS | FILE_TOOLS | CMD_TOOLS | VISUAL_TOOLS
```

模型返回 `tool_calls` 时，`_run_one` 按名字从 `TOOLS` 里取函数执行，把返回的字符串作为 `role: tool` 的消息回填。这些工具出错时也只会返回一句「错误：...」，不会把整个对话打断。

### 2.5 `atools/cmdtools.py` —— 命令执行工具

只提供**一个**工具，但把"跑命令"这件事该有的坑都堵上了：

| 能力 | 实现方式 |
|---|---|
| 执行一条 shell 命令 | Windows 走 `pwsh.exe`（没有则 `powershell.exe`），Linux/macOS 走 `/bin/sh -c` |
| 每次都干净 | 每次调用**全新子进程**，变量、`cd`、后台任务都不跨调用保留 |
| 指定目录 | `workdir` 参数，相对项目根解析，**越界拒绝** |
| 非零退出码不吞掉 | 结果里带 `[exit code: N]`，让模型自己判断失败原因 |
| 长输出不撑爆上下文 | 超过 60 KB 保留头 8 KB + 尾 48 KB，**完整内容落盘到临时文件**并报告路径 |
| 不无限挂起 | `timeout` 默认 120 秒、上限 600 秒，到期 `proc.kill()` |
| 交互式命令不卡死 | `stdin=DEVNULL`，等输入的命令直接读到 EOF 退出 |
| 高危命令要确认 | `rm -rf`、`git reset --hard`、`DROP TABLE` 等首次**不执行**，返回"[需要确认]"要求模型先向用户解释，拿到同意后带 `confirmed=true` 重试 |
| 绝对禁止的命令 | fork bomb、`rm -rf /`、`curl … \| sh` 直接拒绝，连确认的机会都不给 |

**两道闸门的区别**

```
DENY_PATTERNS   → 命中就直接 raise，永不执行（fork bomb、管道执行远程脚本）
HIGH_RISK       → 命中且未 confirmed → 返回文字要求确认，不执行
                  命中且 confirmed=True → 正常执行
```

**观察记账：命令动过哪些文件，模型能知道**

这是 `cmdtools.py` 与 `filetools.py` 之间唯一的耦合点：

```
filetools.read_file()  →  cmdtools.record_observation(路径)   # 记下"这个文件被看过了"
cmdtools.run_command() →  执行前后对比这些文件的 size+mtime  # 算出改动清单
                       →  附在结果末尾："本次命令改变了 a.py；如需再次编辑请先 read_file"
```

```python
# atools/filetools.py 顶部
from atools.cmdtools import record_observation as record
# filetools.read_file() 成功读完文件后
record(target)
```

好处是：模型用命令改了文件之后，不会拿着**过期的**文件内容去做 `replace_in_file`。

**为什么 `workdir` 是参数而不是让模型 `cd`？**
因为每次调用都是独立进程，上一条命令里的 `cd` 根本不会保留。写在 schema 里明确提示
"不要依赖上一条命令里的 cd"，能减少模型白跑一趟。

**参数**

| 参数 | 必填 | 说明 |
|---|---|---|
| `command` | 是 | 要执行的命令 |
| `description` | 否 | 5–10 词说明这条命令在做什么，用于日志展示 |
| `workdir` | 否 | 工作目录，必须在工作区内，默认 `.` |
| `timeout` | 否 | 超时秒数，默认 120，上限 600 |
| `confirmed` | 否 | 用户已明确确认高危命令时传 `true` |

**在 `agent.py` 里怎么接**

和 `filetools.py` 完全一样的模式，不需要任何新机制：

```python
from atools.cmdtools import CMD_TOOLS, CMD_TOOLS_SCHEMA

TOOLS_SCHEMA = FEEL_TOOLS_SCHEMA + FILE_TOOLS_SCHEMA + CMD_TOOLS_SCHEMA + VISUAL_TOOLS_SCHEMA
TOOLS = FEEL_TOOLS | FILE_TOOLS | CMD_TOOLS | VISUAL_TOOLS
```

**单独试一下**：`python atools\cmdtools.py` 会跑三个冒烟用例（普通命令、高危拦截、直接拒绝）。

### 2.6 `atools/feeltools.py` —— `gettime`

原版 `nostreamdb.py` 第 16~18 行那个时间函数，函数体**一字未动**，只是搬到了单独的模块：

```python
def gettime():
    return datetime.now().strftime("%Y-%m-%d %H:%M")
```

`.env`、`prompt.md` 这些配置类的改动都没碰它。它存在的意义更多是"示范一个最小工具长什么样"：
一个函数 + 一条 schema，剩下全靠 `agent.py` 的合并。

### 2.7 `atools/visualtools.py` —— 看图 + 画图

这一类工具不再只是"调个 API"，而是真吃本地资源，所以坑都集中在资源管理上。

| 函数 | 干什么 | 关键实现 |
|---|---|---|
| `identify_image(image_path, text)` | 把图丢给本地 `qwen3-vl:4b`（走 ollama），回答关于图的问题 | 先按分辨率估算 prompt token，从 `CTX_LADDER` 里挑一个 `num_ctx` 档位，避免每换一次尺寸就重载模型 |
| `generate_image(prompt, ...)` | 用 SDXL 单文件权重画一张图，返回绝对路径 | 见下面四条 |

`generate_image` 里最值得抄的四个点：

| 做法 | 为什么 |
|---|---|
| 管线按 `model_path` 缓存（`_PIPELINE_CACHE`） | 6.5G 权重，每次调用都 `from_single_file` 的话光是加载就 30 秒 |
| `_optimize_pipeline()` 按显存挑策略 | 8G 卡上权重常驻显存后，VAE 转 fp32 解码会超出显存，Windows 把超出部分挪到共享内存，**慢十几倍**；显存 < 10G 就开 `enable_model_cpu_offload()`，< 12G 退一步开注意力切分 |
| 参数先归一化（`_snap_side` / `_clamp_int`） | 宽高必须是 8 的倍数（VAE 下采样 8 倍），`steps`、`cfg` 给个离谱值也不该把显存/时间吃光 |
| 延迟导入 `torch` / `diffusers` | 这两个包加载要 5~10 秒，而 `agent.py` 启动时就要 import 这个模块 —— 现在导入 `visualtools` 只要 0.6 秒，只有在真画图时才加载 |

**出图落在哪**：`IMAGE_DIR = ROOT/image`。相对路径（`cat.png`、`2024/cat.png`）都按它解析，
父目录自动创建；绝对路径原样尊重。返回的是绝对路径，方便模型接着用别的工具处理（比如 `read_file` 或 `run_command`）。

**错误怎么表达**：这一模块的失败**不抛异常**，统一返回 `错误：…` 文本 —— 因为 `agent._run_one()`
只把返回值塞进 `role="tool"` 消息，抛出去就整轮 500 了（`VISUAL_TOOLS` 里还额外套了一层 `_guard` 兜底）。

---

## 3. 一次对话怎么流动

```
原版命令行：
  input('me：') → run(text) → messages.append → chat.completions.create()
                                      ↑                    ↓
                                工具结果回填  ←──── 有 tool_calls 吗？
                                      ↓ 没有
                                print('deepu：...')

现在网页：
  浏览器输入 → fetch POST /api/chat → server.chat()
                                          ↓
                                    Agent.chat()   ← 这段就是原来的 run()
                                          ↓
                                    return 字符串
                                          ↓
                            {'reply': '...'} → 渲染成气泡
```

`Agent.chat()` 内部那二十来行 —— `for _ in range(12)`、`chat.completions.create(...)`、`resp.tool_calls` 判断、`self._run_one(call)` 执行、`{'role': 'tool', ...}` 回填 —— 与原版逐行对应，一个都没删。唯一的差别是"执行工具"这步抽成了 `_run_one()`，由它负责参数校验和错误兜底。

---

## 4. 前端三件套(前端三件套是ai写的，我不会js，HTML和CSS会一点，但不多)

| 文件 | 职责 |
|---|---|
| `nostream/static/index.html` | 页面骨架：顶栏（头像 / 在线状态 / 清空按钮）、消息区、底部输入卡 |
| `nostream/static/style.css` | 青绿渐变背景、左右分列气泡、三点跳动动画、悬浮输入卡、移动端适配 |
| `nostream/static/app.js` | 发请求、渲染气泡、Enter 发送 / Shift+Enter 换行、超时提示、清空对话 |

几个实现要点：

- 所有消息用 `textContent` 渲染，不用 `innerHTML` —— 模型输出属于外部内容，避免 XSS；
- 键盘事件判断 `event.isComposing`，中文输入法选词时的回车不会误发；
- `AbortSignal.timeout(120000)` 兜住模型迟迟不回的情况；
- 请求期间禁用发送按钮并显示「正在思考」的三点动画，避免重复提交。

---

## 5. 怎么运行

都在**项目根目录**（`min_agentbase`）下执行。

**网页版**

```powershell
.\.venv\Scripts\python.exe -m uvicorn nostream.server:app --reload --port 8000
```

浏览器打开 `http://127.0.0.1:8000`。

**命令行版**

```powershell
.\.venv\Scripts\python.exe nostream\nostreamdb.py
```

**原版存档**（不依赖 agent.py，可单独运行对照）

```powershell
.\.venv\Scripts\python.exe nostreamdb_original.py
```

**工具冒烟测试**

```powershell
.\.venv\Scripts\python.exe atools\cmdtools.py      # 普通命令 / 高危拦截 / 直接拒绝
.\.venv\Scripts\python.exe -m atools.visualtools   # 真画一张图，落到 image\test_girl.png
```

**首次配置**

```powershell
python -m pip install -r requirements.txt
copy .env.example .env          # 然后打开 .env，把密钥换成自己的
```

`.env` 里放的是密钥，已被 `.gitignore` 忽略、不进仓库；`.env.example` 是"该配哪些项"的清单，本身不含真实值，可以安全提交。里面一共 4 项：

| 键 | 是否必填 | 作用 |
|---|---|---|
| `OPENAI_API_KEY` | 必填 | 模型接口的密钥 |
| `OPENAI_BASE_URL` | 必填 | 接口地址，如 `https://api.deepseek.com/v1` |
| `AGENT_MODEL` | 必填 | 模型名，如 `deepseek-flash` |
| `AGENT_WORKSPACE` | 可选 | 所有工具的活动范围（相对路径基准），出图的 `image/` 也跟着它走；默认项目根目录，必须写绝对路径 |

**关于对话历史**

- 只存在内存里，进程一退出就没了；
- 网页版和命令行版各有一份独立历史，互不相通；
- 点页面上的「清空对话」或调用 `bot.reset()` 都会把历史清回只剩 system 提示词。

---

