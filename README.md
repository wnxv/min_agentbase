# deepu whale 🐋

一个跑在自己电脑上的 AI 聊天助手：能聊天，也能**读写你机器上的文件**。
提供两个入口 —— 命令行和浏览器（网页）。
> 因为这也是我的作业，文件的只能划分我放在了Function.md
> 第一次接触这个项目，建议先看 [prerequisites.md](./prerequisites.md)：
> 它讲清了 `os` / `json` / `dotenv` / `openai` 这些库是干什么的、JSON 和字典的区别、
> 模型返回的对象长什么样，以及 **function calling（工具调用）的完整规范**。
> 看完再读代码会轻松很多。

---

## 目录

- [一、项目框架](#一项目框架)
- [二、目录结构](#二目录结构)
- [三、新手教程：从零跑起来](#三新手教程从零跑起来)
  - [1. 准备环境](#1-准备环境)
  - [2. 克隆仓库](#2-克隆仓库)
  - [3. 安装依赖](#3-安装依赖)
  - [4. 创建 .env 并填入密钥](#4-创建-env-并填入密钥)
- [四、方式一：命令行版](#四方式一命令行版)
- [五、方式二：网页版](#五方式二网页版)
- [六、常见问题](#六常见问题)
- [七、项目发展方向](#七项目发展方向)
- [八、相关文档](#八相关文档)

---

## 一、项目框架

### 整体数据流

```
                          你（用户）
                    ┌─────────┴─────────┐
          浏览器访问  │                   │  终端里敲字
                    ▼                   ▼
             server.py            nostreamdb.py
        (FastAPI + 托管网页)      (命令行循环)
                    └─────────┬─────────┘
                              ▼
                          agent.py
                    ├─ messages[]   对话历史
                    ├─ chat()       工具调用循环
                    └─ TOOLS / TOOLS_SCHEMA
                     ┌────────┴────────┐
                     ▼                 ▼
              大模型 API          filetools.py
            (OpenAI 兼容)      列/搜/读/写/改/删
                     ▲                 │
                     └── 工具结果回传 ──┘
```

### 一次"带工具"的对话发生了什么

```
你 ──问题──▶ agent.chat()
                │
                ├─▶ ① 请求：messages + tools 清单 ──▶ 大模型
                │                                      │
                │   ◀──────────  tool_calls  ──────────┘
                │
                ├─▶ ② 按 name 在 TOOLS 里找到对应函数
                ├─▶ ③ json.loads 解析 arguments 并执行
                ├─▶ ④ 结果作为 role="tool" 追加进 messages
                └─▶ ⑤ 带着工具结果再问一次 ──▶ 大模型
                                               │
                     ◀───── 最终文字回答 ──────┘
```

**关键认知：模型不会执行你的代码。** 它只会输出"我想调 `read_file`，参数是……"，
真正的执行由 `agent.py` 里的循环完成。这也是为什么需要 `TOOLS_SCHEMA`（给模型看的菜单）
和 `TOOLS`（给程序用的名字→函数映射）两份东西。

### 三个核心文件

| 文件 | 一句话职责 |
|---|---|
| `aedition/agent.py` | **大脑**：持有对话历史，调用模型，处理工具调用循环 |
| `aedition/filetools.py` | **手脚**：6 个文件操作工具的实现 + 给模型看的 schema |
| `aedition/server.py` | **门面**：把 `agent.chat()` 包装成 HTTP 接口，顺便把网页发出去 |

---

## 二、目录结构

```
min_agentbase/
├── README.md                  ← 本文
├── prerequisites.md           ← 前备知识（强烈建议先读）
├── Function.md                ← 各文件职责与演进说明
├── requirements.txt           ← 第三方依赖及版本
├── .env.example               ← 配置模板（复制成 .env 后填密钥）
├── .env                       ← 你自己的密钥（不进仓库）
├── LICENSE
├── offical_call.py            ← 最简单的单次调用示例，适合入门
└── aedition/
    ├── agent.py               ← Agent 类：对话与工具调用循环
    ├── filetools.py           ← 文件工具（6 个）
    ├── server.py              ← FastAPI 入口
    ├── nostreamdb.py          ← 命令行入口
    ├── nostreamdb_original.py ← 改造前的原版存档，可单独运行
    └── static/                ← 网页三件套
        ├── index.html
        ├── style.css
        └── app.js
```

---

## 三、新手教程：从零跑起来

### 1. 准备环境

需要两样东西：

| 工具 | 用途 | 检查命令 |
|---|---|---|
| **Python 3.10+** | 运行整个项目（开发环境为 3.12.10） | `python --version` |
| **Git** | 克隆仓库 | `git --version` |

还需要一个**大模型 API Key**（任何 OpenAI 兼容的服务都行，下文以 DeepSeek 为例）：
去 [DeepSeek 开放平台](https://platform.deepseek.com/) 注册 → 创建 API Key → 复制备用。
**这个 Key 相当于密码，不要发给任何人，也不要提交到仓库。**

### 2. 克隆仓库

```powershell
git clone https://gitee.com/wnxvv/min_agentbase.git
cd min_agentbase
```

> 用自己的仓库地址替换上面的 URL 即可。

### 3. 安装依赖

**第 1 步：创建虚拟环境**（只需一次）

**Windows（PowerShell）**

```powershell
python -m venv .venv
```

**macOS / Linux**

```bash
python3 -m venv .venv
```

> 建成之后，解释器位置是固定的：
>
> | 系统 | 解释器路径 |
> |---|---|
> | Windows | `.venv\Scripts\python.exe` |
> | macOS / Linux | `.venv/bin/python` |
>
> 后面所有命令都按这个规则写。**在 Windows 上敲 `.venv/bin/python` 会报
> "无法将…项识别为 cmdlet、函数、脚本文件或可运行程序的名称"** —— 因为 Windows 上没有 `bin` 目录。

**第 2 步：安装依赖**（只需一次）

**Windows（PowerShell）**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS / Linux**

```bash
.venv/bin/python -m pip install -r requirements.txt
```

会装上这 5 个包（版本已锁定）：

```
openai==3.57.0          调用大模型
python-dotenv==1.2.4    读 .env
fastapi==0.165.0        Web 服务
uvicorn==0.54.0         运行 Web 服务
pydantic==2.14.4        定义请求体
```

**第 3 步：验证**

```powershell
.\.venv\Scripts\python.exe -c "import openai, dotenv, fastapi, uvicorn, pydantic; print('依赖 OK')"
```

看到 `依赖 OK` 就说明装好了。

> 💡 为什么命令里都写 `.\.venv\Scripts\python.exe` 而不是直接 `python`？
> 保证用的是**这个项目自己的**解释器。直接敲 `python` 可能用的是系统 Python，
> 里面没有这些包，就会报 `ModuleNotFoundError`。

### 4. 创建 `.env` 并填入密钥

**第 1 步：复制模板**

**Windows（PowerShell）**

```powershell
copy .env.example .env
```

**macOS / Linux**

```bash
cp .env.example .env
```

**第 2 步：打开 `.env`，把这三行填成你自己的**

```ini
OPENAI_API_KEY=sk-在这里填你的密钥
OPENAI_BASE_URL=https://api.deepseek.com/v1
AGENT_MODEL=deepseek-flash
```

| 配置项 | 说明 | 举例 |
|---|---|---|
| `OPENAI_API_KEY` | 你的 API Key，**必填** | `sk-abc123...` |
| `OPENAI_BASE_URL` | 模型服务的接口地址 | DeepSeek：`https://api.deepseek.com/v1` |
| `AGENT_MODEL` | 用哪个模型 | `deepseek-flash` |
| `AGENT_WORKSPACE` | 可选。文件工具里"相对路径"的基准目录，默认项目根目录 | `D:\vscode\min_agentbase` |

**第 3 步：验证配置能读到**

```powershell
.\.venv\Scripts\python.exe -c "import os; from dotenv import load_dotenv; load_dotenv(); print('key 已读到:' , bool(os.environ.get('OPENAI_API_KEY'))); print('model:', os.environ.get('AGENT_MODEL'))"
```

输出 `key 已读到: True` 就对了。

> ⚠️ `.env` 已经在 `.gitignore` 里，`git status` 永远看不到它，也不会被提交。
> **不要**把它改名成 `.env.txt` 之类再提交，那等于把密钥公开。

配置完成后，下面**任选一种**方式运行。

---

## 四、方式一：命令行版

最简单、最适合先验证能不能通。

### 步骤

**1. 进入 `aedition` 目录**

```powershell
cd aedition
```

> 为什么要进这个目录？`nostreamdb.py` 里有 `from agent import Agent`，
> Python 需要在同目录找到 `agent.py`。

**2. 启动**

**Windows（PowerShell）**

```powershell
..\.venv\Scripts\python.exe nostreamdb.py
```

**macOS / Linux**

```bash
../.venv/bin/python nostreamdb.py
```

**3. 看到提示符就说明成功了**

```
me：
```

**4. 开始聊天**

```
me：现在几点了？
deepu：22:43 啦哥，怎么，熬夜又不睡觉？
```

问时间会触发 `gettime` 工具，日志里能看到两轮请求 —— 说明工具调用链路是通的。

**5. 退出**

输入 `exit` 或 `quit`，或者按 `Ctrl+C`。

### 不想 `cd` 也可以

在项目根目录直接跑：

```powershell
.\.venv\Scripts\python.exe aedition\nostreamdb.py
```

### 小贴士

- 对话历史存在**内存**里，退出程序就没了（想持久化见[发展方向](#2-接入标准数据库)）；
- 想看调试日志（比如当前消息条数），需要调日志级别，默认只显示警告；
- 首次提问会慢一两秒，是正常的网络延迟。

---

## 五、方式二：网页版

### 步骤

**1. 进入 `aedition` 目录**

```powershell
cd aedition
```

**2. 启动服务**

**Windows（PowerShell）**

```powershell
..\.venv\Scripts\python.exe -m uvicorn server:app --reload --port 8000
```

**macOS / Linux**

```bash
../.venv/bin/python -m uvicorn server:app --reload --port 8000
```

看到这几行就是起来了：

```
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Application startup complete.
```

参数说明：

| 参数 | 作用 |
|---|---|
| `server:app` | 表示"`server.py` 文件里的 `app` 变量" |
| `--reload` | 改了 `.py` 自动重启（改 `.env` 不会触发，需手动重启） |
| `--port 8000` | 端口，被占用时换成 8001、8080 等 |

**3. 打开浏览器**

访问 <http://127.0.0.1:8000>

**4. 使用**

| 操作 | 效果 |
|---|---|
| 输入文字 → `Enter` | 发送 |
| `Shift + Enter` | 换行（不发送） |
| 右上角「清空对话」 | 清空历史，重开一段对话 |
| 等待回复时 | 按钮转圈、出现三点动画，此时不能再发 |

**5. 停止服务**

回到运行 uvicorn 的那个终端，按 `Ctrl+C`。

> 关掉浏览器**不会**停止服务，它还在后台等你。想彻底停止必须 `Ctrl+C`。

### 不想 `cd` 也可以

在项目根目录，加 `--app-dir` 指定代码目录：

```powershell
.\.venv\Scripts\python.exe -m uvicorn server:app --app-dir aedition --port 8000
```

### 接口一览（想自己调的话）

| 方法 | 路径 | 用途 |
|---|---|---|
| `POST` | `/api/chat` | 请求体 `{"message": "你好"}`，返回 `{"reply": "..."}` |
| `POST` | `/api/reset` | 清空对话 |
| `GET` | `/` | 网页本体 |

FastAPI 自带一个可点的接口文档：<http://127.0.0.1:8000/docs>

---

## 六、常见问题

| 现象 | 原因 | 解决办法 |
|---|---|---|
| `ModuleNotFoundError: No module named 'openai'` | 用了别的 Python 解释器 | 命令里写全 `.\.venv\Scripts\python.exe` |
| `The api_key client option must be set` | `.env` 没建，或不在项目根目录 | 确认 `min_agentbase\.env` 存在且填了 `OPENAI_API_KEY` |
| `AuthenticationError` / 401 | Key 错了或过期 | 去平台重新生成 |
| `NotFoundError: model not found` | `AGENT_MODEL` 写错 | 核对模型名，如 `deepseek-flash` |
| `[Errno 10048] 端口被占用` | 已有一个服务在跑 | 换端口，或杀掉旧进程：`Get-NetTCPConnection -LocalPort 8000 -State Listen \| ForEach-Object { Stop-Process -Id $_.OwningProcess }` |
| 终端里中文变乱码 | Windows 控制台编码问题 | 只是显示问题，不影响功能；可先执行 `chcp 65001` |
| 改了 `.env` 没生效 | `--reload` 只监听 `.py` | 手动重启服务 |
| `ModuleNotFoundError: No module named 'agent'` | 不在 `aedition` 目录下运行 | `cd aedition`，或用 `--app-dir aedition` |
| `.venv/bin/python : 无法将...项识别为 cmdlet...` | **在 Windows 上用了 macOS/Linux 的路径** | 改用 `.\.venv\Scripts\python.exe`；Windows 的虚拟环境里没有 `bin` 目录 |

---

## 七、项目发展方向

下面三件事是最自然的下一步，按"改动大小"从易到难排列。

### 1. 多会话隔离（多实例）

**现状**：`server.py` 里只有一个全局 `agent = Agent()`，所有浏览器标签页共用一段对话，
关掉再开、换个人访问，看到的都是同一段历史。

**目标**：每个会话一个 `Agent`。

```python
# server.py
agents: dict[str, Agent] = {}
agents_lock = threading.Lock()

def get_agent(session_id: str) -> Agent:
    with agents_lock:
        if session_id not in agents:
            agents[session_id] = Agent()      # 新会话 = 新实例 = 新历史
        return agents[session_id]


class ChatIn(BaseModel):
    session_id: str                            # 前端带上
    message: str


@app.post('/api/chat')
def chat(body: ChatIn):
    agent = get_agent(body.session_id)
    with agents_lock:
        reply = agent.chat(body.message)
    return {'reply': reply}
```

前端只需要生成一个 id 并每次带上：

```js
const sid = sessionStorage.getItem('sid') || crypto.randomUUID();
sessionStorage.setItem('sid', sid);
// fetch 时 body: JSON.stringify({ session_id: sid, message: text })
```

**要注意的坑**

- `agents` 是普通 dict，会一直变大 → 需要加"多久没说话就删掉"的清理逻辑
- `agent_lock` 从"保护一个 agent"变成"保护这个 dict"，锁的粒度可以再细化（每个 agent 一把锁）
- 多 worker（`--workers 2`）时内存不共享，必须换成数据库/Redis 存会话

### 2. 接入标准数据库

**现状**：对话历史**只存在内存**，进程一停就清空。项目早期版本用过 SQLite，后来被移除了
（磁盘上可能还留着一个 `aedition/whale.db`，但当前代码已经不读它）。

**目标**：重启服务后还能接着上次聊。

**最小方案：标准库 `sqlite3`**（不用装任何东西）

```sql
CREATE TABLE messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    role       TEXT NOT NULL,     -- system / user / assistant / tool
    data       TEXT NOT NULL,     -- 整条消息的 JSON
    created_at TEXT NOT NULL
);
```

接入点只有两处：

```python
# agent.py —— 启动时读回历史
def __init__(self, ...):
    ...
    self.messages = [{'role': 'system', 'content': prompt}] + self._load()

# agent.py —— 一轮成功结束后写入
def chat(self, text, circle=12):
    start = len(self.messages)
    ...
    # 在 return reply 之前：
    self._save(self.messages[start:])
```

**注意**：`assistant` 消息里可能带 `tool_calls` 结构，`tool` 消息带 `tool_call_id`，
所以**要把整条消息序列化成一个 JSON 存**，而不是只存 `content`。而且 SDK 返回的是
Pydantic 对象，存之前要先 `.model_dump()`。

**进阶方案**：改用 SQLAlchemy + PostgreSQL，把"会话 / 消息 / 工具调用"拆成三张表，
适合多人使用或部署到服务器。

### 3. 在 `filetools.py` 里添加工具

现有 6 个工具：`list_files`、`search_files`、`read_file`、`write_file`、
`replace_in_file`、`delete_file`。

**加一个新工具只要 4 步。** 以"创建目录"为例：

**第 1 步：写函数**（放在 `delete_file` 后面）

```python
@_guard
def make_dir(path):
    """创建目录，父目录不存在会一起创建。"""
    target = _resolve(path)
    if os.path.isdir(target):
        return f'目录已存在：{_rel(target)}'
    os.makedirs(target, exist_ok=True)
    return f'已创建目录 {_rel(target)}'
```

三条规矩：

| 规矩 | 原因 |
|---|---|
| 返回值必须是**字符串** | 它会作为 `content` 塞进 `role="tool"` 消息 |
| 出错抛 `ToolError` | `@_guard` 会把它转成"错误：xxx"返回给模型，对话不会中断 |
| 第一行调 `_resolve(path)` | 统一处理相对/绝对路径 |

**第 2 步：加进 `FILE_TOOLS` 字典**

```python
FILE_TOOLS = {
    'list_files': list_files,
    'search_files': search_files,
    'read_file': read_file,
    'write_file': write_file,
    'replace_in_file': replace_in_file,
    'delete_file': delete_file,
    'make_dir': make_dir,          # ← 新增
}
```

**第 3 步：加进 `FILE_TOOLS_SCHEMA` 列表**（这段是给模型看的"菜单"）

```python
FILE_TOOLS_SCHEMA = [
    # ... 原有的 6 个 ...
    {
        'type': 'function',
        'function': {
            'name': 'make_dir',                      # 必须和 FILE_TOOLS 的键一模一样
            'description': '创建目录，父目录不存在会一起创建',   # 模型靠这句话决定要不要用
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '要创建的目录路径'},
                },
                'required': ['path'],
            },
        },
    },
]
```

**第 4 步：重启服务，测试**

```powershell
# 命令行里直接说：
me：在项目根目录建一个 notes 文件夹
```

如果没有加进 `FILE_TOOLS`，会出现 `KeyError: 'make_dir'`；
如果 schema 里的 `name` 和字典的键不一致，模型调用的名字就找不到函数。

**写 `description` 的建议**：它是模型唯一的判断依据。
"创建目录"太笼统，写清"父目录不存在会一起创建""已存在时不会报错"会让调用更准。

**加其它类型的工具**：同样的四步。比如"发 HTTP 请求"用 `requests`，
"执行命令"用 `subprocess`。但**后者风险很高**（等于把整台机器交给模型），
加之前想清楚，最好加上白名单或人工确认。

---

## 八、相关文档

| 文档 | 内容 |
|---|---|
| [prerequisites.md](./prerequisites.md) | 前备知识：标准库 vs 第三方库、安装步骤、JSON 与 dict 的差别、模型返回对象的完整 JSON、function calling 规范 |
| [Function.md](./Function.md) | 各文件职责、从原版 `nostreamdb.py` 到现在的改造过程 |
| [.env.example](./.env.example) | 配置项模板 |
| [offical_call.py](./offical_call.py) | 最小可运行示例：一次最简单的模型调用 |

---

## License

见 [LICENSE](./LICENSE)。
