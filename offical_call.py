#简单调用
import os
from openai import OpenAI                    #第三方库
from dotenv import load_dotenv               #第三方库
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))
client = OpenAI(
    api_key=os.environ.get('OPENAI_API_KEY'),
    base_url="https://api.deepseek.com/v1",
)

response=client.chat.completions.create(
    model="deepseek-flash",
    messages=[
        {"role":"system","content":"You are a helpful assistant"},
        {"role":"user","content":"Hello"},
    ],
    stream=False,
    reasoning_effort="high",
    extra_body={"thinking": {"type": "enabled"}},
)

print(response.choices[0].message.content)