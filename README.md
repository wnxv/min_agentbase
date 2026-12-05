# deepu whale 🐋

一个跑在自己电脑上的 AI 聊天助手：能聊天，也能**读写你机器上的文件、执行命令、看图、用本地显卡画图**。
提供两个入口 —— 命令行和浏览器（网页）。
> 因为这也是我的作业，文件的职责划分我放在了Function.md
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
  - [1. 多会话隔离](#1-多会话隔离多实例)
  - [2. 接入标准数据库](#2-接入标准数据库)
  - [3. 添加新的工具](#3-在-filetoolspy-里添加工具)
  - [4. 复杂任务下多工具调用的妥善处理](#4-复杂任务下多工具调用的妥善处理构想阶段)
- [八、相关文档](#八相关文档)

---

## 一、项目框架

### 整体数据流

```
                          你（用户）
                    ┌─────────┴─────────┐
          浏览器访问  │                   │  终端里敲字
                    ▼                   ▼
          nostream/server.py      nostream/nostreamdb.py
        (FastAPI + 托管网页)        (命令行循环)
                    └─────────┬─────────┘
                              ▼
                      nostream/agent.py
                    ├─ messages[]   对话历史
                    ├─ chat()       工具调用循环
                    ├─ _run_one()   参数校验 + 分发
                    └─ TOOLS / TOOLS_SCHEMA
              ┌───────────┬───┴───────┬───────────────┐
              ▼           ▼           ▼               ▼
        大模型 API   atools/       atools/         atools/
      (OpenAI 兼容)  filetools.py  cmdtools.py     visualtools.py
                   列/搜/读/写/   run_command      identify_image
                   改/删/建目录                   generate_image
              ▲           │           │               │
              └────── 工具结果回传 ───┴───────────────┘
```

### 一次"带工具"的对话发生了什么

```
你 ──问题──▶ agent.chat()
                │
                ├─▶ ① 请求：messages + tools 清单 ──▶ 大模型
                │                                      │
                │   ◀──────────  tool_calls  ──────────┘
                │
                ├─▶ ② _run_one()：查 TOOLS → 校验参数名 → 执行
                ├─▶ ③ 结果作为 role="tool" 追加进 messages
                └─▶ ④ 带着工具结果再问一次 ──▶ 大模型
                                               │
                     ◀───── 最终文字回答 ──────┘
```

**关键认知：模型不会执行你的代码。** 它只会输出"我想调 `read_file`，参数是……"，
真正的执行由 `agent.py` 里的循环完成。这也是为什么需要 `TOOLS_SCHEMA`（给模型看的菜单）
和 `TOOLS`（给程序用的名字→函数映射）两份东西。

### 核心文件

| 文件 | 一句话职责 |
|---|---|
| `nostream/agent.py` | **大脑**：持有对话历史，调用模型，处理工具调用循环，校验并分发工具调用 |
| `nostream/server.py` | **门面**：把 `agent.chat()` 包装成 HTTP 接口，顺便把网页发出去 |
| `nostream/nostreamdb.py` | **命令行入口**：一个 `input()` 循环，把打字的内容丢给 `agent.chat()` |
| `atools/filetools.py` | **手脚（文件）**：7 个文件操作工具 + 对应 schema |
| `atools/cmdtools.py` | **手脚（命令）**：`run_command` 执行 shell 命令，带超时/截断/高危闸门 |
| `atools/visualtools.py` | **眼睛和手（视觉）**：`identify_image` 看图回答、`generate_image` 用本地显卡画图 |
| `atools/feeltools.py` | **小工具**：`gettime` 当前时间 |
| `prompt.md` | 系统提示词（人设），启动时读进 `Agent` |

### 她现在会做什么（11 个工具）

| 工具 | 能干什么 |
|---|---|
| `gettime` | 获取当前日期时间 |
| `list_files` / `search_files` | 列目录、按名字搜文件 |
| `read_file` / `write_file` / `replace_in_file` / `delete_file` | 读、写、精确替换、删文件 |
| `create_folder` | 建目录（父目录一起建） |
| `run_command` | **执行任意 shell 命令**，返回 stdout/stderr 和退出码 |
| `identify_image` | 把图片丢给本地 `qwen3-vl:4b`（走 ollama），回答"图里有几个人""写的什么字" |
| `generate_image` | 用本地 SDXL 权重画一张图，**默认存到项目根目录的 `image/` 下**，返回绝对路径 |

**⚠️ 关于 `run_command`**：它等于把终端交给模型。虽然内置了三道防护
（`workdir` 越界拒绝、高危命令要求确认、fork bomb 之类直接拒绝），
**但它仍然能读写任意文件、安装软件、发网络请求**。在自己电脑上只给自己用时问题不大，
一旦要给别人用，务必先看[发展方向第 4 条](#4-复杂任务下多工具调用的妥善处理构想阶段)
和 `cmdtools.py` 顶部的安全说明。

**⚠️ 关于画图**：`generate_image` 要 6.5G 的 SDXL 权重 + 一块像样的显卡。
管线加载一次后会**常驻缓存**（第二次画同一个模型不再重读磁盘）；
显存 < 10G 时自动开 CPU 卸载 + VAE 分块解码，一张图约 30~60 秒。
没有 CUDA 也能跑，但会退回 CPU，慢到基本没法用。

---

## 二、目录结构

```
min_agentbase/
├── README.md                  ← 本文
├── prerequisites.md           ← 前备知识（强烈建议先读）
├── Function.md                ← 各文件职责与演进说明
├── requirements.txt           ← 第三方依赖及版本
├── prompt.md                  ← 系统提示词（人设），agent 启动时读它
├── .env.example               ← 配置模板（复制成 .env 后填密钥）
├── .env                       ← 你自己的密钥（不进仓库）
├── LICENSE
├── offical_call.py            ← 最简单的单次调用示例，适合入门
├── nostreamdb_original.py     ← 改造前的原版存档，可单独运行
├── image/                     ← generate_image 的默认出图目录（没有会自动创建）
├── atools/                    ← 所有工具，一个文件一类，各自导出 TOOLS / TOOLS_SCHEMA
│   ├── __init__.py
│   ├── filetools.py           ← 文件工具（7 个）
│   ├── cmdtools.py            ← 命令工具（run_command，带超时/截断/高危闸门）
│   ├── feeltools.py           ← gettime
│   └── visualtools.py         ← 看图（ollama·qwen3-vl）+ 画图（diffusers·SDXL）
└── nostream/                  ← 应用本体
    ├── __init__.py
    ├── agent.py               ← Agent 类：对话循环 + 工具分发（_run_one）
    ├── server.py              ← FastAPI 入口
    ├── nostreamdb.py          ← 命令行入口
    ├── whale.db               ← 早期 SQLite 存档，当前代码不读它
    └── static/                ← 网页三件套
        ├── index.html
        ├── style.css
        └── app.js
```

> 两个包都用**绝对包导入**（`from atools.filetools import ...`、`from nostream.agent import Agent`），
> 所以从项目根目录跑最省事；`server.py` / `nostreamdb.py` 里也加了三行 `sys.path` 引导，
> 所以 `cd nostream` 之后再跑、或者 `uvicorn --app-dir nostream`，同样能起来。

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

会装上这 9 个包（版本已锁定）：

```
openai==3.57.0          调用大模型
python-dotenv==1.2.4    读 .env
fastapi==0.165.0        Web 服务
uvicorn==0.54.0         运行 Web 服务
pydantic==2.14.4        定义请求体
ollama==0.6.5           看图（identify_image）
diffusers==0.43.0       画图（generate_image）的 SDXL 管线
pillow==13.0.0          visualtools 里要 from PIL import Image
accelerate==1.16.0      显存 < 10G 时开 CPU 卸载，否则解码会慢十几倍
```

**第 3 步：验证**

```powershell
.\.venv\Scripts\python.exe -c "import openai, dotenv, fastapi, uvicorn, pydantic, ollama, diffusers, PIL, accelerate; print('依赖 OK')"
```

看到 `依赖 OK` 就说明装好了。

> 💡 为什么命令里都写 `.\.venv\Scripts\python.exe` 而不是直接 `python`？
> 保证用的是**这个项目自己的**解释器。直接敲 `python` 可能用的是系统 Python，
> 里面没有这些包，就会报 `ModuleNotFoundError`。

**第 4 步（只有画图才需要）：装 torch + 准备本地模型**

torch 的 CUDA 版本要按显卡选，没法在 `requirements.txt` 里通用地 pin，单独装：

```powershell
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu132
```

确认装对了（`True` 表示能用到显卡）：

```powershell
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

没有 NVIDIA 显卡就装 CPU 版（`pip install torch`，不带 index-url），程序能跑，但出图会非常慢。

两个本地模型：

| 工具 | 需要什么 | 怎么准备 |
|---|---|---|
| `identify_image` | ollama + `qwen3-vl:4b` | 先装 [ollama](https://ollama.com/)，再 `ollama pull qwen3-vl:4b` |
| `generate_image` | SDXL 单文件权重（`.safetensors`） | 路径写在 `atools/visualtools.py` 的 `DEFAULT_MODEL_PATH` |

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
| `AGENT_WORKSPACE` | 可选。所有工具里"相对路径"的基准目录，默认项目根目录；出图的 `image/` 也跟着它走 | `D:\vscode\min_agentbase` |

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

**1. 在项目根目录打开终端**

不用 `cd` 进子目录，命令里写清路径就行。

> 想进目录跑也可以：`cd nostream` 之后用 `..\.venv\Scripts\python.exe nostreamdb.py`。
> 两种方式都行 —— 入口脚本里加了三行 `sys.path` 引导，包导入和脚本导入都能找到模块。

**2. 启动**

**Windows（PowerShell）**

```powershell
.\.venv\Scripts\python.exe nostream\nostreamdb.py
```

**macOS / Linux**

```bash
.venv/bin/python nostream/nostreamdb.py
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

### 不想敲路径也可以

从根目录用模块方式跑（效果一样）：

```powershell
.\.venv\Scripts\python.exe -m nostream.nostreamdb
```

### 小贴士

- 对话历史存在**内存**里，退出程序就没了（想持久化见[发展方向](#2-接入标准数据库)）；
- 想看调试日志（比如当前消息条数），需要调日志级别，默认只显示警告；
- 首次提问会慢一两秒，是正常的网络延迟。

---

## 五、方式二：网页版

### 步骤

**1. 在项目根目录启动服务**

**Windows（PowerShell）**

```powershell
.\.venv\Scripts\python.exe -m uvicorn nostream.server:app --reload --port 8000
```

**macOS / Linux**

```bash
.venv/bin/python -m uvicorn nostream.server:app --reload --port 8000
```

> 也可以先 `cd nostream`，再 `..\.venv\Scripts\python.exe -m uvicorn server:app --reload --port 8000`。

看到这几行就是起来了：

```
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Application startup complete.
```

参数说明：

| 参数 | 作用 |
|---|---|
| `nostream.server:app` | 表示"`nostream/server.py` 文件里的 `app` 变量"（`cd` 进 `nostream` 后写成 `server:app`） |
| `--reload` | 改了 `.py` 自动重启（改 `.env` 不会触发，需手动重启） |
| `--port 8000` | 端口，被占用时换成 8001、8080 等 |

**2. 打开浏览器**

访问 <http://127.0.0.1:8000>

**3. 使用**

| 操作 | 效果 |
|---|---|
| 输入文字 → `Enter` | 发送 |
| `Shift + Enter` | 换行（不发送） |
| 右上角「清空对话」 | 清空历史，重开一段对话 |
| 等待回复时 | 按钮转圈、出现三点动画，此时不能再发 |

**4. 停止服务**

回到运行 uvicorn 的那个终端，按 `Ctrl+C`。

> 关掉浏览器**不会**停止服务，它还在后台等你。想彻底停止必须 `Ctrl+C`。

### 另一种起法：`--app-dir`

不用写包名，加 `--app-dir` 指定代码目录（入口脚本里的 `sys.path` 引导会让 `atools` 也找得到）：

```powershell
.\.venv\Scripts\python.exe -m uvicorn server:app --app-dir nostream --port 8000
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
| `ModuleNotFoundError: No module named 'atools'` / `'nostream'` | 启动时项目根不在 `sys.path` | 在**项目根目录**跑；或用 `-m nostream.server`、`-m nostream.nostreamdb`；uvicorn 可加 `--app-dir nostream` |
| `ModuleNotFoundError: No module named 'torch'`（出图时报） | 只装了 `requirements.txt`，没装 torch | 按[安装依赖第 4 步](#3-安装依赖)单独装 torch |
| `错误：模型文件不存在：...` | `DEFAULT_MODEL_PATH` 指向的 SDXL 权重不在本机 | 改 `atools/visualtools.py` 里的 `DEFAULT_MODEL_PATH`，或把权重放到那个路径 |
| 出图很慢、任务管理器里显存爆满 | 权重常驻显存 + VAE 转 fp32 解码，超出部分被挪到共享内存 | 代码已按显存自动降级（CPU 卸载 / 注意力切分）；还不够就减小 `width`、`height` 或 `steps` |
| 看图报 ollama 连接失败 | 本地 ollama 没启动或没拉模型 | `ollama serve`，再 `ollama pull qwen3-vl:4b` |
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
（磁盘上可能还留着一个 `nostream/whale.db`，但当前代码已经不读它）。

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

### 3. 在 `atools/filetools.py` 里添加工具

现有 7 个工具：`list_files`、`search_files`、`read_file`、`write_file`、
`replace_in_file`、`delete_file`、`create_folder`。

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

**加其它类型的工具**：同样的四步。命令执行类的工具在 [atools/cmdtools.py](./atools/cmdtools.py)，
它示范了这类工具**必须**配齐的东西：超时、输出截断、工作目录校验、高危命令闸门。
再往上加（比如"发 HTTP 请求""操作数据库"）可以照抄这个骨架 —— 但每加一个，
模型能碰到的东西就多一样，**风险是叠加的**。

**一次加一整类工具**：[atools/visualtools.py](./atools/visualtools.py) 是这种写法 ——
好几个函数 + 一个 `VISUAL_TOOLS` 字典 + 一个 `VISUAL_TOOLS_SCHEMA` 列表，
`agent.py` 那边只是多 `+ VISUAL_TOOLS_SCHEMA`、多 `| VISUAL_TOOLS` 一次合并，
对话循环和 `_run_one()` 一行都不用改。

### 4. 复杂任务下多工具调用的妥善处理（构想阶段）

> 这一条还没有实现，只是把问题、现状和几条可能的思路记下来。**欢迎补充意见。**

#### 现状：串行执行 + 全量回填 + 全量重来

现在的代码是这样一个结构：

```python
for _ in range(circle):                          # 最多 12 轮
    resp = 调用模型(messages)
    if not resp.tool_calls: return resp.content  # 没有工具调用 = 最终答案

    for call in resp.tool_calls:                 # ← 一次可能有好几个
        result = self._run_one(call)             # ← 一个接一个，串行
        messages.append({'role': 'tool', ...})   # ← 逐个回填
    # 循环回到开头：带着全部工具结果重新问模型
```

也就是说：

```
第 N 轮：模型一次吐出 [call_1, call_2, call_3]
              │
              ├─ call_1 执行 → 结果1 进 messages
              ├─ call_2 执行 → 结果2 进 messages      ← 不管 call_1 成功没成功
              └─ call_3 执行 → 结果3 进 messages
              │
第 N+1 轮：把含 3 条结果的 messages 整体丢回模型，让它重新判断
```

#### 复杂任务为什么一定会暴露问题

任务一复杂，工具调用次数必然上去，量变引起质变，冒出三个新情况：

| 情况 | 表现 |
|---|---|
| **一次返回多个 call** | 模型会把"能一起做的"打包返回，比如同时读 3 个文件。现在的 `for` 会串行跑，白白浪费可以并行的机会 |
| **模型在猜参数** | 任务链一长，模型不可能每步都确知参数。它会给 `path` 猜个"大概是对"的值，然后靠下一轮结果纠错 |
| **前面的失败污染后面的** | `call_1` 是"读 config.json"，失败了；`call_2` 是"按 config 内容改 setting.py"，仍然照跑，于是改出个错的东西 |

第三点最要命 —— **现在只要有一个工具返回不符合预期，后面的工具仍然会盲目执行**。

顺带一提：模型其实有一定的自我纠错能力。第 N+1 轮它看到 `messages` 里多了几条工具结果，
这一轮给出的 `tool_calls` 往往比上一轮更贴合任务（因为它多了信息）。这是当前设计的优点 ——
但**前提是模型能看懂"哪一步失败了"**，而现在的回填方式并不能保证这一点。

#### 问题的本质：工具结果缺少"状态"

现在回填的内容长这样（全部都是**普通字符串**）：

```python
{'role': 'tool', 'tool_call_id': call.id, 'content': '错误：文件不存在：config.json'}
{'role': 'tool', 'tool_call_id': call.id, 'content': '已写入 setting.py'}
```

模型只能靠**读中文**来判断成功还是失败。可行，但很脆：

```
① 成功/失败没有结构化标记 → 模型可能把 "错误：..." 当成正常返回
② 失败原因没有分类     → 分不清"参数错（该改参数重试）"和"环境错（重试也没用）"
③ 无法表达"跳过了"     → 因为前一步失败而没执行的工具，该怎么告诉模型？
```

#### 还没想清楚的地方

- 依赖关系到底怎么拿？让模型在参数里声明，还是靠"文件路径"反推？
- 中止策略太激进，会不会让本来能靠后面步骤补救的任务提前失败？
- 并行执行时，`run_command` 这种会改环境的工具怎么和只读工具混在一起跑？
- 失败重试的判定标准（`retryable`）由工具作者写死，还是让模型判断？
- 如果模型连续几轮都在同一个地方失败，怎么跳出死循环（现在只靠 `circle` 上限兜底，最后返回一句"工具调用太多了"）？

这些都没有答案。目前能确定的是：**先把工具结果的状态表达清楚**，
后面的策略才有判断依据。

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
