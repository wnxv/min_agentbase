# 前备知识

> 读 `atools/*.py` 和 `nostream/*.py` 之前需要知道的东西。顺序：**库 → JSON → 模型返回的对象 → function calling**。
> 文中所有模型返回的 JSON 都是真实抓取的，不是编的。

---

## 一、标准库 vs 第三方库

| | 标准库 | 第三方库 |
|---|---|---|
| 谁写的 | Python 官方 | 其他人 / 公司 |
| 要不要装 | **不用**，装完 Python 就自带 | **要** `pip install` |
| 能不能保证存在 | 能 | 不能，别人机器上可能没装 |
| 本项目例子 | `os`、`json`、`datetime`、`logging`、`sqlite3`、`threading` | `openai`、`python-dotenv`、`fastapi`、`uvicorn`、`pydantic` |

判断方法：随便找个 Python 环境，`import 模块名`，不报错就是标准库。

### 本项目用到的库一览

| 代码里的写法 | 实际包名 | 类型 | 作用 | 出现在 |
|---|---|---|---|---|
| `import os` | os | 标准库 | 拼路径、读环境变量 | 几乎每个文件 |
| `import json` | json | 标准库 | dict ↔ JSON 字符串互转 | `agent.py` |
| `from datetime import datetime` | datetime | 标准库 | 取当前时间 | `agent.py` |
| `import logging` | logging | 标准库 | 输出日志 | `agent.py`、`server.py` |
| `import sqlite3` | sqlite3 | 标准库 | SQLite 数据库 | （早期版本用过） |
| `from dotenv import load_dotenv` | **python-dotenv** | 第三方 | 读 `.env` 文件 | `agent.py` |
| `from openai import OpenAI` | **openai** | 第三方 | 调用大模型 | `agent.py` |
| `from fastapi import FastAPI` | **fastapi** | 第三方 | 提供 HTTP 接口 | `server.py` |
| `import uvicorn` | **uvicorn** | 第三方 | 运行 FastAPI | `server.py` |
| `from pydantic import BaseModel` | **pydantic** | 第三方 | 定义请求体的结构 | `server.py` |
| `from filetools import ...` | — | 本地模块 | 自己的文件 | `agent.py` |

> ⚠️ **import 名 ≠ 包名**：
> `pip install python-dotenv` → 代码里写 `from dotenv import ...`。
> `openai`、`fastapi`、`uvicorn`、`pydantic` 三者名字相同，没有这个问题。

---

## 二、逐个介绍

### 1. `os` —— 和操作系统打交道（标准库）

本项目只用到其中一小部分：

| 函数 | 作用 | 例子 |
|---|---|---|
| `os.path.abspath(__file__)` | 当前这个 `.py` 文件的**绝对路径** | `D:\...\nostream\agent.py` |
| `os.path.dirname(p)` | 取上一级目录 | `D:\...\nostream` |
| `os.path.join(a, b)` | 拼路径 | `D:\...\min_agentbase\.env` |
| `os.environ.get('KEY')` | 读环境变量，**没有就返回 `None`** | `os.environ.get('AGENT_MODEL')` |

`agent.py` 这一行是把几个函数套起来：

```python
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))
```

从里往外读：

1. `__file__` → `D:\...\nostream\agent.py`
2. `abspath` → 同上（转成绝对路径）
3. `dirname` 第一次 → `D:\...\nostream`
4. `dirname` 第二次 → `D:\...\min_agentbase`（项目根）
5. `join(..., '.env')` → `D:\...\min_agentbase\.env`

**为什么不写死路径？** 换台电脑、换个目录就失效了。用 `__file__` 算出来的路径永远跟着代码走。

**为什么用 `os.path.join` 而不是 `+ '\\' +`？** Windows 用 `\`，Linux/macOS 用 `/`，`join` 会按当前系统自动选。

### 2. `datetime` —— 时间（标准库）

```python
def gettime():
    return datetime.now().strftime("%Y-%m-%d %H:%M")
```

| 部分 | 含义 |
|---|---|
| `datetime.now()` | 当前本地时间（一个对象，形如 `2026-11-24 22:21:55.493`） |
| `.strftime("...")` | 按模板转成字符串 |

常用格式符：

| 符 | 含义 | 例子 |
|---|---|---|
| `%Y` | 四位年份 | 2026 |
| `%m` | 月（01-12） | 11 |
| `%d` | 日（01-31） | 24 |
| `%H` | 时（00-23） | 22 |
| `%M` | 分（00-59） | 21 |
| `%S` | 秒 | 55 |

所以上面那句返回的就是 `2026-11-24 22:21`。

### 3. `json` —— JSON 与 Python 对象互转（标准库）

四个函数，两两成对：

| 函数 | 方向 | 操作对象 |
|---|---|---|
| `json.dumps(obj)` | Python 对象 → JSON **字符串** | 字符串 |
| `json.loads(text)` | JSON **字符串** → Python 对象 | 字符串 |
| `json.dump(obj, f)` | Python 对象 → 写入**文件** | 文件对象 |
| `json.load(f)` | 从**文件**读 → Python 对象 | 文件对象 |

> 记忆点：带 **s** 的是 **s**tring（字符串）。`json.load` 需要文件对象，传字符串会报
> `AttributeError: 'str' object has no attribute 'read'`。

本项目用到的那句：

```python
arg = json.loads(call.function.arguments or '{}')
```

`call.function.arguments` 是**字符串**（比如 `'{"path": "a.txt"}'`），要先 `loads` 成 dict，才能 `TOOLS[name](**arg)` 展开成参数。

`ensure_ascii=False` 的作用：默认 `dumps` 会把中文变成 `\u4f60\u597d`，加上它就保持 `你好` 原样。

### 4. `dotenv` —— 读 `.env`（第三方：python-dotenv）

**解决什么问题**：API Key 不能写死在代码里（会跟着代码提交出去），也不方便每次 `export`。

做法：把密钥写在项目根目录的 `.env` 文件里

```
OPENAI_API_KEY=sk-xxxx
OPENAI_BASE_URL=https://api.deepseek.com/v1
AGENT_MODEL=deepseek-flash
```

代码里一句 `load_dotenv('.env')`，就会把这几行**写进 `os.environ`**，之后用 `os.environ.get('OPENAI_API_KEY')` 取。

三个细节：

- 默认 `override=False`：如果系统里**已经有**同名环境变量，`.env` 里的值**不会覆盖它**（方便临时用命令行改一下试试）。
- `.env` 必须加进 `.gitignore`，否则密钥会进仓库。
- 装的时候叫 `python-dotenv`，写代码时 `import dotenv`。

### 5. `openai` —— 调用大模型（第三方）

官方 SDK。DeepSeek、Moonshot、通义等很多服务都兼容"OpenAI 格式"，所以换个 `base_url` 就能用。

```python
client = OpenAI(
    api_key=os.environ.get('OPENAI_API_KEY'),
    base_url=os.environ.get('OPENAI_BASE_URL'),   # 不填就默认官方地址
)

res = client.chat.completions.create(
    model=os.environ.get('AGENT_MODEL'),
    messages=messages,      # 对话历史（list[dict]）
    tools=TOOLS_SCHEMA,     # 告诉模型有哪些工具可用
)
```

要点：

- `create()` 是**同步**调用，会一直阻塞到模型返回（所以 `server.py` 里要写成 `def` 而不是 `async def`）。
- 返回的 `res` **不是 dict**，而是一个 Pydantic 对象，要用 **点号** 访问：`res.choices[0].message`。

### 6. 其它（详见 `Function.md`）

- `fastapi`：把 Python 函数变成 HTTP 接口
- `uvicorn`：运行 FastAPI 的服务器
- `pydantic`：定义"请求体长什么样"，并自动校验

---

## 三、安装第三方库的步骤

### 第 1 步：建虚拟环境（只需一次）

```powershell
cd D:\vscode\front-backend\min_agentbase
python -m venv .venv
```

**为什么要虚拟环境？**
每个项目的依赖版本可能冲突（A 项目要 `fastapi 0.1`，B 项目要 `fastapi 0.2`）。虚拟环境给每个项目一个独立的 `site-packages`，互不干扰，也不会污染系统 Python。

### 第 2 步：装依赖（只需一次）

**方式 A：直接用虚拟环境里的解释器（推荐，最不容易搞错）**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**方式 B：先激活再装**

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

> 为什么总是 `python -m pip` 而不是直接 `pip`？
> `pip` 可能是**另一个** Python 的 pip，装到别处去了，你运行程序时又找不到。
> `python -m pip` 保证"用哪个 python，就装到哪个 python 里"。

**装单个包 / 指定版本**

```powershell
.\.venv\Scripts\python.exe -m pip install requests
.\.venv\Scripts\python.exe -m pip install "openai==3.57.0"
```

### 第 3 步：验证

```powershell
.\.venv\Scripts\python.exe -m pip list
.\.venv\Scripts\python.exe -c "import openai, dotenv, fastapi, uvicorn, pydantic; print('ok')"
```

### 常见坑

| 现象 | 原因 | 解决 |
|---|---|---|
| `ModuleNotFoundError: No module named 'openai'` | 装到了别的 Python 里 | 用 `.\.venv\Scripts\python.exe -m pip install ...` |
| `pip 不是内部或外部命令` | PATH 里没有 pip | 改用 `python -m pip` |
| 下载超时 | 网络 | 加镜像：`-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| `ImportError: cannot import name 'xxx'` | 包版本太老 | 升级：`python -m pip install -U 包名` |
| 装完还是报旧错 | 装了两个版本 | `python -m pip list` 检查，必要时 `uninstall` |

---

## 四、JSON 简介，以及与 dict 的差别

### JSON 是什么

**一种纯文本的数据格式**，用来在不同语言、不同程序之间传数据。它只有 6 种类型：

| 类型 | 写法 | 对应 Python |
|---|---|---|
| 对象 object | `{"name": "小明", "age": 18}` | `dict` |
| 数组 array | `[1, 2, 3]` | `list` |
| 字符串 string | `"hello"`（**只能双引号**） | `str` |
| 数字 number | `18`、`3.14` | `int` / `float` |
| 布尔 | `true` / `false` | `True` / `False` |
| 空 | `null` | `None` |

### JSON 和 Python dict 的关键差别

| | JSON | Python dict |
|---|---|---|
| 本质 | **字符串**（一段文本） | 内存里的对象 |
| 键 | **必须是双引号字符串** | 任意可哈希对象（常是字符串） |
| 引号 | `"` （单引号非法） | `'` `"` 都行 |
| 布尔 | `true` / `false` | `True` / `False` |
| 空值 | `null` | `None` |
| 注释 | **不支持** | 支持 `#` |
| 尾逗号 | **不允许** `[1,2,]` | 允许 |
| 值能放什么 | 只有上面 6 种 | 任意对象（函数、类实例、datetime…） |
| 元组/集合 | 没有，只有 array | `tuple`、`set` 都是独立类型 |
| 时间 | 没有类型，只能存字符串 | `datetime` 对象 |

```python
import json

d = {'name': '小明', 'age': 18, 'ok': True, 'tags': None}
s = json.dumps(d, ensure_ascii=False)
print(s)              # {"name": "小明", "age": 18, "ok": true, "tags": null}
print(type(s))        # <class 'str'>

back = json.loads(s)
print(back['age'] + 1)   # 19
```

注意 `True` 变成了 `true`、`None` 变成了 `null` —— **JSON 只有小写**。

**为什么工具函数要返回 `str(...)`？**
因为工具结果要塞进 `{'role': 'tool', 'content': ...}`，而 `content` **必须是字符串**。模型接口不接受 dict。

---

## 五、模型返回的对象长什么样

### 层级

```
res                                   ← client.chat.completions.create() 的返回值
└── choices                         ← 列表（默认只有 1 个元素）
    └── [0]
        ├── index
        ├── finish_reason             ← "stop" 正常结束 / "tool_calls" 要调工具 / "length" 被截断
        └── message                   ← resp = res.choices[0].message
            ├── role                  ← "assistant"
            ├── content               ← 文本回复
            └── tool_calls            ← 列表 或 None
                └── [0]
                    ├── id            ← 唯一的调用编号，回填时要用
                    ├── type          ← "function"
                    └── function
                        ├── name      ← 工具名，如 "gettime"
                        └── arguments ← **JSON 字符串**，如 "{}" 或 "{\"path\":\"a.txt\"}"
```

### A. 普通回答（没有工具调用）—— 真实样例

```json
{
  "id": "0d6b86cf-c96a-494e-8104-5adf710767ea",
  "choices": [
    {
      "finish_reason": "stop",
      "index": 0,
      "logprobs": null,
      "message": {
        "content": "你好呀，很高兴见到你！",
        "refusal": null,
        "role": "assistant",
        "annotations": null,
        "audio": null,
        "function_call": null,
        "tool_calls": null,
        "reasoning_content": ""
      }
    }
  ],
  "created": 1795530167,
  "model": "deepseek-flash",
  "object": "chat.completion",
  "metadata": null,
  "moderation": null,
  "service_tier": null,
  "system_fingerprint": "bc19ba97cbe016479903222bb1578db6",
  "usage": {
    "completion_tokens": 8,
    "prompt_tokens": 277,
    "total_tokens": 285,
    "prompt_cache_hit_tokens": 0,
    "prompt_cache_miss_tokens": 277
  }
}
```

> `logprobs`、`refusal`、`audio`、`annotations` 这些是 SDK 为了兼容各家服务商而保留的字段，本项目一个都用不到，值为 `null` 忽略即可。

### B. 工具调用（模型要求执行 `gettime`）—— 真实样例

```json
{
  "id": "8a6b1825-42ef-4781-9d04-3201a93038ca",
  "choices": [
    {
      "finish_reason": "tool_calls",
      "index": 0,
      "logprobs": null,
      "message": {
        "content": "",
        "refusal": null,
        "role": "assistant",
        "annotations": null,
        "audio": null,
        "function_call": null,
        "tool_calls": [
          {
            "id": "call_00_HbPEp9CpSXKQWlOZSneq7292",
            "function": {
              "arguments": "{}",
              "name": "gettime"
            },
            "type": "function",
            "index": 0
          }
        ],
        "reasoning_content": "The user asks what time it is. I should call the gettime tool."
      }
    }
  ],
  "created": 1795530168,
  "model": "deepseek-flash",
  "object": "chat.completion",
  "usage": {
    "completion_tokens": 38,
    "prompt_tokens": 275,
    "total_tokens": 313,
    "prompt_cache_hit_tokens": 128,
    "prompt_cache_miss_tokens": 147
  }
}
```

**从这份 JSON 能看出三件关键的事：**

1. `finish_reason` 是 `"tool_calls"`（不是 `"stop"`）—— 模型在说"我要调工具，别把这话当最终回答"。
2. `content` 是**空字符串** —— 工具调用这一轮通常没有给人看的文字。
3. `arguments` 是**字符串** `"{}"` —— 不是 dict！要自己 `json.loads`。

### 点号访问对照表

| 想拿的东西 | 写法 | 类型 |
|---|---|---|
| 完整响应 | `res` | `ChatCompletion` 对象 |
| 第一条结果 | `res.choices[0]` | `Choice` 对象 |
| 模型消息 | `resp = res.choices[0].message` | `ChatCompletionMessage` 对象 |
| 文本内容 | `resp.content` | `str`（工具调用时是 `""`） |
| 是否要调工具 | `resp.tool_calls` | `list` **或 `None`** |
| 第几个调用 | `resp.tool_calls[0]` / `for call in resp.tool_calls` | `ChatCompletionMessageToolCall` |
| 调用编号 | `call.id` | `str`，回填时用 |
| 工具名 | `call.function.name` | `str` |
| 工具参数 | `call.function.arguments` | **`str`（JSON 文本）** |
| 结束原因 | `res.choices[0].finish_reason` | `str` |
| token 用量 | `res.usage.total_tokens` | `int` |

### 三个容易踩的坑

**① `resp.tool_calls` 可能是 `None`**

```python
if not resp.tool_calls:      # 用 if not，不要写 if resp.tool_calls == [] 
    return resp.content or ''
```

**② `arguments` 必须先解析**

```python
arg = json.loads(call.function.arguments or '{}')   # or '{}' 兜住空字符串
result = TOOLS[call.function.name](**arg)
```

直接 `TOOLS[name](**call.function.arguments)` 会报
`TypeError: argument after ** must be a mapping, not str`。

**③ `reasoning_content` 不要回传给模型**

DeepSeek 的推理模型会把"思考过程"放在这个字段里。它只用于展示，**回传会导致报错**，
所以真正要回填给模型的只有 `role` / `content` / `tool_calls` 这三样。

---

## 六、function calling 与 TOOLS：调用模型时必须遵守的规范

### 核心认知：模型不会执行你的代码

模型只能输出**文字**。所谓"调用工具"，其实是模型输出一段特殊格式的文本：
"我想调 `gettime`，参数是 `{}`，编号是 `call_00_HbP...`"。

**真正的执行，是你的 Python 代码完成的。** 这就是 `agent.py` 注释里那句
"模型并不会真的调用，调用其实是由程序完成的"。

### 一次工具调用的完整时序

```
你                                模型                    你的代码
│                                  │                        │
├─ 请求1: messages + tools ───────>│                        │
│                                  │ 决定要调工具            │
│<─ 响应1: tool_calls=[gettime] ───┤                        │
│                                                           │
│  ① 执行 TOOLS['gettime']()  ──────────────────────────────>│
│  ② 把结果作为 role='tool' 追加进 messages ─────────────────>│
│                                                           │
├─ 请求2: messages（多了 tool 结果）─>│                      │
│<─ 响应2: content="19:01 啦哥～" ───┤                        │
│                                                           │
└─ 返回给用户
```

对应 `agent.py` 里的 `for _ in range(circle)` 循环 —— **循环的意义就是"反复问，直到模型不再要工具"**。

### 三样东西，各管一段

| 东西 | 在哪 | 作用 | 类比 |
|---|---|---|---|
| `TOOLS_SCHEMA` | 请求里的 `tools=` 参数 | **告诉模型**有哪些工具、叫什么、参数是什么类型 | 餐厅的**菜单** |
| `TOOLS` | 你代码里的 dict | **给程序**用：名字 → 真正的 Python 函数 | 厨房的**出菜流程** |
| `role='tool'` 消息 | 下一次请求的 `messages` | 把执行结果**送回给模型** | 把做好的菜**端回去** |

```python
# 菜单：给模型看的，必须严格按 JSON Schema 写
TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "gettime",                      # ← 和下面 TOOLS 的键必须一致
            "description": "获取当前的日期和时间",     # ← 模型靠它决定要不要调
            "parameters": {"type": "object", "properties": {}},
        },
    },
] + FILE_TOOLS_SCHEMA

# 厨房：给程序用的，键名必须和 schema 里的 name 完全一致
TOOLS = {'gettime': gettime, **FILE_TOOLS}
```

**为什么两个都要？** 模型只会回你一个**字符串** `"gettime"`，它不认得、也不能调用你的函数。
程序必须自己拿这个名字去 `TOOLS` 里查，才能找到真正要执行的函数。
名字对不上 → `KeyError`。

### `parameters` 的写法（JSON Schema）

```json
{
  "type": "object",
  "properties": {
    "path":    {"type": "string",  "description": "文件路径，相对项目根目录"},
    "start":   {"type": "integer", "description": "起始行号，默认 1"},
    "content": {"type": "string",  "description": "要写入的完整内容"},
    "mode":    {"type": "string",  "enum": ["overwrite", "append"]},
    "replace_all": {"type": "boolean"}
  },
  "required": ["path"]
}
```

| 关键字 | 含义 |
|---|---|
| `type` | 参数类型：`string` / `integer` / `number` / `boolean` / `array` / `object` |
| `description` | **模型判断怎么填就靠这个**，写得越清楚越好 |
| `enum` | 只能从这几个值里选 |
| `required` | 必传的参数名（不写就是都可选） |

### 必须遵守的 5 条硬规范

违反任何一条，接口都会返回 400 错误。

**① `tools` 是**列表**，每项形如 `{"type": "function", "function": {...}}`**

**② `function.name` 只能是字母、数字、下划线，且必须与 `TOOLS` 的键一致**

**③ 模型返回 `tool_calls` 后，`arguments` 是字符串，要自己 `json.loads`**

**④ 每条 `tool` 消息必须带 `tool_call_id`，且等于对应 `call.id`**

```python
self.messages.append({
    'role': 'tool',              # ← 注意是 tool，不是 tools
    'tool_call_id': call.id,     # ← 不是 call_tool_id，不是 call_id
    'content': str(result),      # ← 必须是字符串；不是 context
})
```

**⑤ 一轮可能返回**多个** `tool_calls`，必须全部回填，一个都不能漏**

```python
for call in resp.tool_calls:     # 用 for，不要只处理 [0]
    ...
```

### 消息角色速查

| role | 谁写的 | 必须带什么 |
|---|---|---|
| `system` | 你 | `content` |
| `user` | 你（用户输入） | `content` |
| `assistant` | 模型 | `content` 和/或 `tool_calls` |
| `tool` | 你（工具执行结果） | `tool_call_id` + `content` |

> 没有 `tool_result`、没有 `tools`、没有 `function` 这些角色。字段名也没有 `context`、`call_tool_id` 这种写法。

### 常见错误对照

| 错误写法 | 会出什么事 |
|---|---|
| `{'role': 'user', 'context': text}` | 400：缺 `content` |
| `{'role': 'tools', ...}` | 400：role 不认识 |
| `'call_tool_id': call.id` | 400：缺 `tool_call_id` |
| `TOOLS[name](**call.function.arguments)` | `TypeError: ... must be a mapping, not str` |
| `json.load(arguments)` | `AttributeError: 'str' object has no attribute 'read'` |
| 只处理 `resp.tool_calls[0]` | 漏掉其他调用，下一轮请求 400 |
| 把 `reasoning_content` 塞回 messages | 部分服务商直接报错 |

---

## 七、把全套串起来：`agent.py` 的 `chat()` 逐段注释

```python
def chat(self, text, circle=12):
    number = len(self.messages)                  # 记下当前位置，出错时好回滚
    self.messages.append({'role': 'user', 'content': text})

    for _ in range(circle):                      # 最多来回 12 次，防止死循环
        res = self.client.chat.completions.create(   # ← 一次 HTTP 请求
            model=self.model,                    #   用哪个模型
            messages=self.messages,              #   全部历史（含之前的工具结果）
            tools=TOOLS_SCHEMA,                  #   菜单
        )
        resp = res.choices[0].message            # ← 取出助手消息

        self.messages.append(resp)               # 助手消息也要进历史，否则下一轮缺上下文

        if not resp.tool_calls:                  # 没有再要工具 → 这就是最终回答
            return resp.content or ''            #   `or ''` 兜住 None

        for call in resp.tool_calls:             # 可能要调多个工具
            name = call.function.name            # "gettime"
            arg = json.loads(call.function.arguments or '{}')   # 字符串 → dict
            result = TOOLS[name](**arg)          # 真正执行本地函数
            self.messages.append({
                'role': 'tool',
                'tool_call_id': call.id,         # 必须和模型给的 id 对上
                'content': str(result),          # 必须转成字符串
            })

    return '（这轮工具调用次数太多了，先停，再问一次）'   # 循环用尽
```

**这段 20 行的代码，就是整个 function calling 的全部机制。** 没有魔法。

---

## 八、一张图总结

```
.env  ──load_dotenv──>  os.environ  ──>  OpenAI(api_key=...)
                                              │
messages(list[dict]) ────────────────────────>│ create()
tools=TOOLS_SCHEMA  ─────────────────────────>│
                                              ↓
                                         res（对象）
                                              ↓
                              res.choices[0].message = resp
                                              ↓
                        ┌─────────────────────┴─────────────────────┐
                   tool_calls 为空                            tool_calls 有值
                        ↓                                          ↓
                resp.content 就是答案              json.loads(call.function.arguments)
                        ↓                                          ↓
                     return                          TOOLS[call.function.name](**arg)
                                                                   ↓
                                                messages.append({'role':'tool', ...})
                                                                   ↓
                                                          回到循环开头再问一次
```
