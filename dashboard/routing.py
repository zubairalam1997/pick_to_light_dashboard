from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    re_path(r'ws/enter_key/$', consumers.EnterKeyConsumer.as_asgi()),
     re_path(r'ws/led-status/$', consumers.LedStatusConsumer.as_asgi()),
]

# routing.py (in your project)
