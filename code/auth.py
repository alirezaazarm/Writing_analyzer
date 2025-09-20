import requests
import json
from config import SMS_PANEL_KEY, SMS_TEMPLATE_NUM


def send_SMS_verification_code(phone_number):
    CODE = 123456  # random 6 digit number
    url = "https://api.sms.ir/v1/send/verify"
    headers = {
        'Content-Type': 'application/json',
        'x-api-key': SMS_PANEL_KEY
    }
    data = {
        "mobile": str(phone_number),
        "templateId": SMS_TEMPLATE_NUM,
        "parameters": [
            {"name": "Code", "value": str(CODE)}  
        ]
    }
    response = requests.post(url, headers=headers, data=json.dumps(data))
    if response.status_code == 200:
        return CODE
    else:
        return None