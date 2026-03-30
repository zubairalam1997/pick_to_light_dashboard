import json
import redis
from channels.generic.websocket import AsyncWebsocketConsumer
from asgiref.sync import sync_to_async
import logging
from .tasks import esl_update_task
from .models import buffer

logger = logging.getLogger(__name__)

# Initialize Redis client
redis_client = redis.StrictRedis(host='localhost', port=6380, db=0)

class EnterKeyConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        # Accept the WebSocket connection
        await self.accept()
        logger.info("WebSocket connection accepted.")

    async def disconnect(self, close_code):
        # Handle WebSocket disconnection
        logger.info("WebSocket connection closed.")

    async def receive(self, text_data):
        try:
            # Parse incoming message to get MAC address
            data = json.loads(text_data)
            mac = data.get('mac')
            if not mac:
                await self.send(text_data=json.dumps({'error': 'MAC address is required'}))
                return

            # Print received MAC address
            print("pressed mac", mac)

            # Save the MAC address to the buffer (if needed)
            # await sync_to_async(buffer.objects.create)(mac=mac)
            # logger.info(f"MAC address {mac} saved to buffer.")

            # Try to offload esl_update_task to Celery
            try:
                await sync_to_async(esl_update_task.delay)(mac)
                logger.info(f"Task dispatched for MAC address: {mac}")
                await self.send(text_data=json.dumps({'message': 'MAC address saved and task dispatched'}))
            except Exception as task_error:
                logger.error(f"Failed to dispatch task for MAC address {mac}: {task_error}")
                await self.send(text_data=json.dumps({'error': 'Failed to dispatch task'}))

        except Exception as e:
            logger.error(f"Error in receive method: {e}")
            await self.send(text_data=json.dumps({'error': 'An error occurred while processing your request'}))


# consumers.py
import json
from channels.generic.websocket import AsyncWebsocketConsumer

class LedStatusConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        await self.channel_layer.group_add("led_status", self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard("led_status", self.channel_name)

    async def led_status_update(self, event):
        await self.send(text_data=json.dumps(event["data"]))
