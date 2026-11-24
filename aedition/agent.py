import json
import logging         #不懂，这是ai加进去的，说是‘诊断输出’
import os
from datetime import datetime
from dotenv import load_dotenv
from openai import OpenAI
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))

#放在 load_dotenv 之后导入
from filetools import FILE_TOOLS, FILE_TOOLS_SCHEMA 

logger=logging.getLogger(__name__)        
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
]+FILE_TOOLS_SCHEMA
TOOLS={'gettime':gettime,**FILE_TOOLS}

# 系统级提示词
prompt=('会撒娇，喜欢吃白饭，有鲸鱼尾巴/尾鳍，性格聪明但懒，拒绝被认为“胖”'
        '说话要像真人一样自然，可以用口语、偶尔停顿、带点个人语气，不要用首先、其次、最后这种作文式结构')

class Agent:
    """一次对话生成一个Agent实例，messages存在实例上"""
    def __init__(self,client=None,model=None,system_prompt=prompt):
        self.client=client or OpenAI(
            api_key=os.environ.get('OPENAI_API_KEY'),
            base_url=os.environ.get('OPENAI_BASE_URL'),
        )
        self.model=model or os.environ.get('AGENT_MODEL')
        self.system_prompt=system_prompt
        self.messages=[{'role':'system','content':system_prompt}]

    def reset(self):
        """清空对话历史，重开一段对话，但实例不变"""
        self.messages=[{'role':'system','content':self.system_prompt}]


    def chat(self,text,circle=12):
        """发送一条消息，返回模型的回复。"""
        number=len(self.messages)
        self.messages.append({'role': 'user', 'content': text})
        logger.info('current: %d', len(self.messages))

        try:              #这个捕获异常是ai加的，说是严谨...
            for _ in range(circle):
                res=self.client.chat.completions.create(
                    model=self.model,
                    messages=self.messages,
                    tools=TOOLS_SCHEMA
                )
                resp=res.choices[0].message
                self.messages.append(resp)
                if not resp.tool_calls:
                    reply=resp.content or ''
                    return reply
                for call in resp.tool_calls:
                    name=call.function.name
                    arg=json.loads(call.function.arguments or '{}')
                    result=TOOLS[name](**arg)
                    self.messages.append({
                        'role':'tool',
                        'tool_call_id':call.id,
                        'content':str(result),
                    })
            logger.warning('达到 %d 轮工具调用上限', circle)
            return '（这轮工具调用次数太多了，先停，再问一次）'
        except Exception:
            #ai:失败时回滚，避免半截消息污染对话历史
            del self.messages[number:]
            raise

    # def _run_tool(self, call):
    #     name = call.function.name
    #     func = TOOLS.get(name)
    #     try:
    #         args=json.loads(call.function.arguments or '{}')
    #         if not isinstance(args,dict):
    #             return '错误：工具参数必须是 JSON 对象'
    #         return str(func(**args))
    #     except Exception as exc:
    #         return f'错误：{exc}'
