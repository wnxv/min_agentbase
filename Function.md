# 项目功能与文件职责说明

本文记录「把本地命令行的对话程序改造成浏览器可访问的聊天程序」过程中，每个文件负责什么、原代码搬去了哪里、以及为什么这样拆。

---

## 0. 目录一览

```
min_agentbase/
├── .env                        # 密钥与模型配置（不进版本库）
├── .env.example                # 配置项清单（只有键名，不含真实值）
├── requirements.txt            # 依赖清单
├── Function.md                 # 本文
└── aedition/
    ├── agent.py                # 【核心】对话逻辑，可被任意程序调用
    ├── filetools.py            # 【工具】读写删查文件，带沙箱限制
    ├── server.py               # 【Web】FastAPI 服务，把 agent 暴露成 HTTP 接口
    ├── nostreamdb.py           # 【入口】命令行版，18 行的壳子
    ├── nostreamdb_original.py  # 【存档】改造前的原版，完全独立可运行
    ├── whale.db                # 【数据】对话历史，SQLite（首次运行自动生成，不入版本库）
    └── static/
        ├── index.html          # 页面结构
        ├── style.css           # 样式
        └── app.js              # 交互逻辑
```

---

## 1. 起点：原来的 `nostreamdb.py`

原文件一共 63 行，用行号切一刀就能看出它其实住着两样东西：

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
| `messages` 全局变量 → `self.messages` | 全局变量意味着「整个进程只有一个对话」，终端里没问题，网页开两个标签页就会串台 |
| `print(f'whale：{...}')` → `return resp.content` | Web 拿不到 stdout，只能拿返回值 |
| `print(f'current:...')` → `logger.info` | 同上，改成日志，服务端可见 |
| 抛异常前 `del self.messages[snapshot:]` 回滚 | 原代码先 `append` user 消息再请求，请求一失败，那条坏消息就永远留在历史里，之后每轮都报错 |
| `TOOLS[name]` → `TOOLS.get(name)`、10 轮用尽给兜底话术 | 模型瞎编函数名会 `KeyError` 直接把服务打成 500；原代码轮数用尽是**静默退出**，网页上表现为「她没有反应」 |

`gettime` 和 `system_prompt` 这两样一个字都没动；`TOOLS_SCHEMA` / `TOOLS` 也只是在末尾追加了文件工具，原来那条 `gettime` 依旧排第一。

#### 对话历史持久化（SQLite，仅用标准库）

`Agent` 会把每一轮成功结束的消息写进同目录下的 `whale.db`，进程重启后自动读回来，所以上下文不会丢。

只有一张表：

```sql
CREATE TABLE messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    role       TEXT NOT NULL,
    data       TEXT NOT NULL,   -- 整条消息的 JSON，含 tool_calls / tool_call_id
    created_at TEXT NOT NULL
);
```

几个设计点：

- **只存真正的对话**：`system` 提示词不入库，启动时用代码里的 `SYSTEM_PROMPT` 拼在最前面。这样改人设立刻生效，不用清库。
- **一轮写一次**：`chat()` 走到最后才把这一轮新增的消息一起写进去；中途报错会回滚内存、也不落库，所以库里不会出现「有 tool_calls 却没有对应 tool 结果」的残缺对话。
- **连接用完就关**：每次读写都开一个新连接（`with` + `finally: close()`），规避 sqlite 连接不能跨线程共用的问题。
- **不想要就关掉**：`Agent(db_path=None)` 就是原来的纯内存模式。

**接口速查**

```python
from agent import Agent

bot = Agent()                     # 默认把历史存到同目录 whale.db
bot = Agent(db_path=None)         # 纯内存，不落盘
bot = Agent(db_path='other.db')   # 换一个库文件
reply = bot.chat('你好')           # 返回字符串；工具调用循环在其中完成
bot.reset()                       # 清空历史（同时清空数据库）
```

### 2.2 `server.py` ← 原文件没有的，全新文件

它只做一件事：**把原来的 `run()` 从「终端里的函数」改造成「浏览器能敲的门」**。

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
    bot = Agent()                    # 新增：创建对话对象
    while True:
        text = input('me：').strip()
        if text in ('exit', 'quit'):
            print('那再见~~~')
            break
        if not text:
            continue                 # 新增：空回车不再白耗一次 API
        try:
            reply = bot.chat(text)   # 改为拿返回值
        except Exception as exc:
            print(f'出错了：{exc}')  # 新增：断网不再让整个程序崩掉
            continue
        print(f'whale：{reply}')     # 在这里打印，观感与以前一致
```

### 2.4 `filetools.py` —— 文件操作工具

给模型装了 6 个能真正动磁盘的工具：

| 工具 | 作用 | 类别 |
|---|---|---|
| `list_files(path=".", pattern="*")` | 列出目录内容（目录 / 文件 / 大小） | 查 |
| `search_files(pattern, path=".")` | 按文件名递归搜索，支持 `*` `?` | 查 |
| `read_file(path, start=1, end=None)` | 读文本，返回带行号的内容，可指定行范围 | 读 |
| `write_file(path, content, mode="overwrite")` | 新建 / 覆盖 / 追加（`mode="append"`） | 改 |
| `replace_in_file(path, old, new)` | 精确替换；原文不唯一时要求 `replace_all=true` | 改 |
| `delete_file(path)` | 删除单个文件 | 删 |

**沙箱规则（防手滑）**

- 所有路径都必须落在工作目录内，默认是项目根目录；`../../Windows/win.ini` 和 `D:\Windows\win.ini` 都会被拒绝；
- `.env`、`.git`、`.venv`、`whale.db`、`__pycache__` 一律不读、不写、不删；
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
                                print('whale：...')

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

## 4. 前端三件套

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

**关于 `whale.db`**

- 第一次运行会自动在 `aedition/` 下生成，之后的每一轮对话都会写进去；
- 网页版和命令行版**共用同一个库**，所以在网页聊完，终端里接着聊也是连贯的；
- 想彻底清空历史：点页面上的「清空对话」，或者直接删掉 `whale.db`；
- 已经加进 `.gitignore`，不会被提交。

---

## 6. 已知限制与后续可做

| 限制 | 说明 | 升级方向 |
|---|---|---|
| 所有人共用一个对话 | 按当前设计，全局只有一个 `Agent` 实例 | 改成 `dict[session_id, Agent]`，前端带上会话 id |
| 非流式输出 | 整段返回，配「思考中」动画 | 后端 `StreamingResponse` + generator，前端读 `response.body` 逐块渲染 |
| 历史会一直变长 | 只增不减，聊久了会顶到模型上下文上限 | 按条数/轮数裁剪，或对旧消息做摘要压缩 |
| 单 worker | 单个 `Agent` 实例 + 单个库文件，多 worker 会互相打架 | 改成按会话分库并加锁，再考虑开多 worker |
| 文件工具会真的改磁盘 | 模型有可能误改、误删文件（已在沙箱内并保护关键文件） | 需要更严时用 `AGENT_WORKSPACE` 收窄范围，或给写/删加人工确认 |
