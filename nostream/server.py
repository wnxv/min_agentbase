import logging
import os
import sys
import threading

# 直接 python nostream/server.py 时把项目根加进 sys.path，让 atools/nostream 能按包导入
if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from nostream.agent import Agent

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')

app = FastAPI(title='deepu whale')
agent = Agent()

# 所有人共用一个Agent，串行化避免并发请求把对话历史写乱
agent_lock = threading.Lock()


class ChatIn(BaseModel):
    message: str


@app.post('/api/chat')
def chat(body: ChatIn):
    # 用 def 而不是 async def：OpenAI 客户端是同步阻塞的，FastAPI 会丢到线程池执行
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail='消息不能为空')
    try:
        with agent_lock:
            reply = agent.chat(text)
    except Exception as exc:
        logging.getLogger(__name__).exception('模型调用失败')
        raise HTTPException(status_code=502, detail=f'模型调用失败：{exc}')
    return {'reply': reply}


@app.post('/api/reset')
def reset():
    with agent_lock:
        agent.reset()
    return {'ok': True}


app.mount('/', StaticFiles(directory=STATIC_DIR, html=True), name='static')


if __name__ == '__main__':
    import uvicorn

    uvicorn.run(app, host='127.0.0.1', port=8000)
