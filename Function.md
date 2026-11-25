# 项目功能与文件职责说明

本文记录「把本地命令行的对话程序改造成浏览器可访问的聊天程序」过程中，每个文件负责什么、原代码搬去了哪里、以及为什么这样拆。还有本人的内心话

---

## 0. 目录一览

```
min_agentbase/
├── .env                        # 密钥与模型配置（不进版本库）
├── .env.example                # 配置项清单（只有键名，不含真实值）
├── requirements.txt            # 库依赖清单
├── Function.md                 # 本文
└── aedition/
    ├── agent.py                # 【核心】对话逻辑，可被任意程序调用
    ├── filetools.py            # 【工具】读写删查文件，带沙箱限制
    ├── server.py               # 【Web】FastAPI 服务，把 agent 暴露成 HTTP 接口，ai写的
    ├── nostreamdb.py           # 【入口】命令行版，18 行的壳子
    ├── nostreamdb_original.py  # 【存档】改造前的原版，完全独立可运行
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

原版另外存了一份在 `aedition/nostreamdb_original.py`，**63 行内容一字未改**，`system_prompt` 与 `agent.py` 中的逐字符相等，可以直接 `python nostreamdb_original.py` 运行，不依赖任何新文件。

---

## 2. 各个 `.py` 的职能

### 2.1 `agent.py` ← 原文件的第 1~56 行

| 你原来写的 | 现在的位置 |
|---|---|
| 第 7 行 `load_dotenv(...)` | 原样，文件顶部 |
| 第 9–13 行 `examples=OpenAI(...)`、`model=...` | 搬进 `Agent.__init__()` |
| 第 16–18 行 `def gettime()` | **一字未动** |
| 第 19–30 行 `TOOLS_SCHEMA` / `TOOLS` | 结构未动，末尾追加了 `filetools.py` 的 6 个文件工具 |
| 第 31–34 行 `system_prompt` / `messages` | 提示词文字未动，`messages` 挪成实例属性 |
| 第 35–56 行 `def run(text):` | 变成 `Agent.chat(text)`，流程与签名不变 |

它的唯一对外承诺是：**给一段文字，返回一段文字**。不再 `print`，因此命令行和网页可以共用同一份逻辑。

这里改了 5 个点，都是为了「别人能调用它」：

| 改动 | 为什么 |
|---|---|
| `messages` 全局变量 → `self.messages` | 全局变量改成实例属性，终端与网页不会串台，但两个网页会串台 |
| `print(f'deepu：{...}')` → `return resp.content` | Web 拿不到 stdout，只能拿返回值 |
| `print(f'current:...')` → `logger.info` | 同上，改成日志，服务端可见 |
| (这一条ai加的)抛异常前 `del self.messages[snapshot:]` 回滚 | 原代码先 `append` user 消息再请求，请求一失败，那条坏消息就永远留在历史里，之后每轮都报错 |


`TOOLS_SCHEMA` / `TOOLS` 在末尾追加了文件工具，原来那条 `gettime` 依旧排第一。

#### 对话历史只在内存里

`Agent` 只把消息放在实例属性 `self.messages` 上，**不落盘**：进程重启、点「清空对话」、刷新页面后新建实例，历史都会从头开始。`system` 提示词每次都从代码里的 `prompt` 重新拼在最前面，所以改人设立刻生效。

**接口速查**

```python
from agent import Agent

deepu = Agent()                     # 每个实例一份独立历史，存在内存里
Res = bot.chat('你好')           # 返回字符串；工具调用循环在其中完成
deepu.reset()                       # 清空历史，回到只剩 system 提示词
```

### 2.2 `server.py` ← 原文件没有的，全新文件，ai加的web框架，不是很懂...

它做一件事：**把原来的 `run()` 从「终端里的函数」改造成「浏览器能访问的函数」**。

| 端点 | 作用 |
|---|---|
| `POST /api/chat` | 收 `{"message": "..."}`，调用 `agent.chat()`，返回 `{"reply": "..."}` |
| `POST /api/reset` | 清空对话（等价于原来的「重启程序」） |
| `GET /` | 托管 `static/` 目录，顺手把页面发出去，前后端同源，不需要 CORS |

两个看起来奇怪的写法，都是必要条件：

- **端点写成 `def` 而不是 `async def`**：项目使用的是 `OpenAI` 同步客户端，写成 `async def` 会阻塞整个事件循环，一个人提问全站卡死；写成 `def`，FastAPI 会自动丢到线程池执行。
- **加了 `threading.Lock()`**：因为当前不做会话隔离，所有请求共享同一个 `Agent` 实例，两个请求同时进来会把 `messages` 插成乱序。

错误码约定：空消息返回 `400`，模型调用异常返回 `502` 并带上原因，前端据此显示提示而不是白屏。

### 2.3 `nostreamdb.py` ← 原文件的第 57~63 行

现在只剩 18 行，交互逻辑与原版一致，只是把 `run(text)` 换成 `bot.chat(text)`：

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

### 2.4 `filetools.py` —— 文件操作工具，嘿嘿，能看懂，也会用，但我可能写不出来

在函数区写了6个能真正动磁盘的函数：

| 函数 | 作用 | 类别 |
|---|---|---|
| `list_files(path=".", pattern="*")` | 列出目录内容（目录 / 文件 / 大小） | 查 |
| `search_files(pattern, path=".")` | 按文件名递归搜索，支持 `*` `?` | 查 |
| `read_file(path, start=1, end=None)` | 读文本，返回带行号的内容，可指定行范围 | 读 |
| `write_file(path, content, mode="overwrite")` | 新建 / 覆盖 / 追加（`mode="append"`） | 改 |
| `replace_in_file(path, old, new)` | 精确替换；原文不唯一时要求 `replace_all=true` | 改 |
| `delete_file(path)` | 删除单个文件 | 删 |

**安全规则（防手滑）（现在被我注释掉了，也就是说现在的函数有点危险）**

- `delete_file` 只删普通文件，**不删目录、不递归**；
- 读上限 200 KB、写上上限 1 MB、目录最多列 200 项、搜索最多 100 条；含 `\x00` 的二进制文件不读；
- 每次写入 / 替换 / 删除都会用 `logger.warning` 记一笔，日志里能查到。

**想换个工作目录**：在 `.env` 里加 `AGENT_WORKSPACE=D:\some\dir`，工具就只在这个目录里活动。

**怎么接进对话**：`agent.py` 里只加了两行合并逻辑，其它流程完全不变：

```python
TOOLS_SCHEMA = [ ...原来的 gettime... ] + FILE_TOOLS_SCHEMA
TOOLS = {'gettime': gettime, **FILE_TOOLS}
```

模型返回 `tool_calls` 时，`_run_tool` 按名字从 `TOOLS` 里取函数执行，把返回的字符串作为 `role: tool` 的消息回填。这些工具出错时也只会返回一句「错误：...」，不会把整个对话打断。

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

`Agent.chat()` 内部那二十来行 —— `for _ in range(10)`、`chat.completions.create(...)`、`resp.tool_calls` 判断、`TOOLS[name](**arg)` 执行、`{'role': 'tool', ...}` 回填 —— 与原版逐行对应，一个都没删。

---

## 4. 前端三件套(前端三件套是ai写的，我不会js，HTML和CSS会一点，但不多)

| 文件 | 职责 |
|---|---|
| `static/index.html` | 页面骨架：顶栏（头像 / 在线状态 / 清空按钮）、消息区、底部输入卡 |
| `static/style.css` | 青绿渐变背景、左右分列气泡、三点跳动动画、悬浮输入卡、移动端适配 |
| `static/app.js` | 发请求、渲染气泡、Enter 发送 / Shift+Enter 换行、超时提示、清空对话 |

几个实现要点：

- 所有消息用 `textContent` 渲染，不用 `innerHTML` —— 模型输出属于外部内容，避免 XSS；
- 键盘事件判断 `event.isComposing`，中文输入法选词时的回车不会误发；
- `AbortSignal.timeout(120000)` 兜住模型迟迟不回的情况；
- 请求期间禁用发送按钮并显示「正在思考」的三点动画，避免重复提交。

---

## 5. 怎么运行

**网页版**

```powershell
cd D:\vscode\front-backend\min_agentbase\aedition
..\.venv\Scripts\python.exe -m uvicorn server:app --reload --port 8000
```

浏览器打开 `http://127.0.0.1:8000`。

**命令行版**

```powershell
cd D:\vscode\front-backend\min_agentbase\aedition
..\.venv\Scripts\python.exe nostreamdb.py
```

**原版存档**（不依赖 agent.py，可单独运行对照）

```powershell
cd D:\vscode\front-backend\min_agentbase\aedition
..\.venv\Scripts\python.exe nostreamdb_original.py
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
| `AGENT_WORKSPACE` | 可选 | 文件工具的活动范围，默认项目根目录，必须写绝对路径 |

**关于对话历史**

- 只存在内存里，进程一退出就没了；
- 网页版和命令行版各有一份独立历史，互不相通；
- 点页面上的「清空对话」或调用 `bot.reset()` 都会把历史清回只剩 system 提示词。

---

