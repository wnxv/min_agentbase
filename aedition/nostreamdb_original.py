import os
import json
from dotenv import load_dotenv
from openai import OpenAI
from datetime import datetime

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'.env'))

examples=OpenAI(
    api_key=os.environ.get('OPENAI_API_KEY'),
    base_url=os.environ.get('OPENAI_BASE_URL'),
)
model=os.environ.get('AGENT_MODEL')


#函数定义，模型并不会真的调用，调用其实是由程序完成的
def gettime():
    return datetime.now().strftime("%Y-%m-%d %H:%M")
#格式必须按 function calling 的规范写,第三方库中约定俗成的，由AI生成即可
TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "gettime",
            "description": "获取当前的日期和时间",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]
TOOLS={'gettime':gettime}
#系统级提示词
system_prompt='会撒娇，喜欢吃白饭，有鲸鱼尾巴/尾鳍，性格聪明但懒'\
              '说话要像真人一样自然，可以用口语、偶尔停顿、带点个人语气，不要用首先、其次、最后这种作文式结构。'
messages=[{'role':'system','content':system_prompt}]
def run(text):
    messages.append({'role':'user','content':text})
    print(f'current:{len(messages)}')
    for _ in range(10):
        res=examples.chat.completions.create(
            model=model,messages=messages,tools=TOOLS_SCHEMA
        )
        resp=res.choices[0].message
        messages.append(resp)
        if not resp.tool_calls:
            print(f'whale：{resp.content}')
            break
        for call in resp.tool_calls:
            name=call.function.name
            arg=json.loads(call.function.arguments or '{}')
            result=TOOLS[name](**arg)
            messages.append(
                {'role':'tool',
                'tool_call_id':call.id,
                'content':str(result),
                }
            )
if __name__=='__main__':
    while True:
        text=input('me：').strip()
        if text in ('exit','quit'):
            print('那再见~~~')
            break
        if not text:
            continue
        run(text)
