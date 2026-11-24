import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))

# 放在 load_dotenv 之后导入，filetools 才能读到 .env 里的 AGENT_WORKSPACE
from filetools import FILE_TOOLS, FILE_TOOLS_SCHEMA  # noqa: E402

logger = logging.getLogger(__name__)   # 用模块名当 logger 的名字，是惯例

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'whale.db')


# 函数定义，模型并不会真的调用，调用其实是由程序完成的
def gettime():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# 格式必须按 function calling 的规范写,第三方库中约定俗成的，由AI生成即可
TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "gettime",
            "description": "获取当前的日期和时间",
            "parameters": {"type": "object", "properties": {}},
        },
    },
] + FILE_TOOLS_SCHEMA
TOOLS = {'gettime': gettime, **FILE_TOOLS}

# 系统级提示词
SYSTEM_PROMPT = ('会撒娇，喜欢吃白饭，有鲸鱼尾巴/尾鳍，性格聪明但懒，拒绝被认为“胖”'
                 '说话要像真人一样自然，可以用口语、偶尔停顿、带点个人语气，不要用首先、其次、最后这种作文式结构。')


def _as_dict(message):
    """把 openai SDK 返回的 Pydantic 对象统一成普通 dict，才能存进 JSON。"""
    if isinstance(message, dict):
        return message
    data = message.model_dump(exclude_none=True)
    data.pop('reasoning_content', None)  # 推理过程不需要回传给模型
    return data


class MessageStore:
    """用 SQLite 存对话；传 db_path=None 就退化成纯内存。"""

    def __init__(self, path):
        self.path = path
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path)
        try:
            with conn:  # 正常结束自动 commit，抛异常自动 rollback
                yield conn
        finally:
            conn.close()

    def load(self):
        with self._connect() as conn:
            rows = conn.execute('SELECT data FROM messages ORDER BY id').fetchall()
        return [json.loads(row[0]) for row in rows]

    def append(self, messages):
        if not messages:
            return
        now = datetime.now().isoformat(timespec='seconds')
        rows = []
        for m in messages:
            data = _as_dict(m)
            rows.append((data.get('role', ''), json.dumps(data, ensure_ascii=False), now))
        with self._connect() as conn:
            conn.executemany(
                'INSERT INTO messages (role, data, created_at) VALUES (?, ?, ?)', rows
            )

    def clear(self):
        with self._connect() as conn:
            conn.execute('DELETE FROM messages')


class Agent:
    """一次对话对应一个 Agent 实例，messages 存在实例上而不是模块全局变量里。"""

    def __init__(self, client=None, model=None, system_prompt=SYSTEM_PROMPT, db_path=DEFAULT_DB_PATH):
        self.client = client or OpenAI(
            api_key=os.environ.get('OPENAI_API_KEY'),
            base_url=os.environ.get('OPENAI_BASE_URL'),
        )
        self.model = model or os.environ.get('AGENT_MODEL')
        self.system_prompt = system_prompt
        self.store = MessageStore(db_path) if db_path else None
        # system 提示词不入库：库里只存真正的对话，改代码能立刻生效
        self.messages = [{'role': 'system', 'content': system_prompt}]
        if self.store:
            history = self.store.load()
            if history:
                self.messages.extend(history)
                logger.info('从 %s 恢复了 %d 条历史消息', self.store.path, len(history))

    def reset(self):
        self.messages = [{'role': 'system', 'content': self.system_prompt}]
        if self.store:
            self.store.clear()

    def _persist(self, start):
        """把 start 之后新增的消息写库；第 0 条是 system，永远不入库。"""
        if self.store:
            self.store.append(self.messages[start:])

    def chat(self, text, max_rounds=10):
        """发送一条消息，返回模型的最终文本回复。"""
        snapshot = len(self.messages)
        self.messages.append({'role': 'user', 'content': text})
        logger.info('current: %d', len(self.messages))

        try:
            for _ in range(max_rounds):
                res = self.client.chat.completions.create(
                    model=self.model, messages=self.messages, tools=TOOLS_SCHEMA
                )
                resp = res.choices[0].message
                self.messages.append(resp)
                if not resp.tool_calls:
                    reply = resp.content or ''
                    self._persist(snapshot)  # 整轮成功后一次性入库
                    return reply
                for call in resp.tool_calls:
                    self.messages.append({
                        'role': 'tool',
                        'tool_call_id': call.id,
                        'content': self._run_tool(call),
                    })
            logger.warning('达到 %d 轮工具调用上限', max_rounds)
            self._persist(snapshot)
            return '（这轮工具调用太多了，我先停一下，哥你再问一次？）'
        except Exception:
            # 失败时回滚，避免半截消息污染对话历史
            del self.messages[snapshot:]
            raise

    def _run_tool(self, call):
        name = call.function.name
        func = TOOLS.get(name)
        try:
            args = json.loads(call.function.arguments or '{}')
            if not isinstance(args, dict):
                return '错误：工具参数必须是 JSON 对象'
            return str(func(**args))
        except Exception as exc:
            return f'错误：{exc}'
