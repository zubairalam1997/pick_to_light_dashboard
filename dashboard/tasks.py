import redis
from celery import shared_task
from django.utils import timezone
from .models import buffer, WorkTable, AsnSchedule, trolley_data
import requests
import json

# Initialize Redis client
# Initialize Redis client
redis_client = redis.StrictRedis(host='localhost', port=6380, db=0)


# Constants or configuration if needed

url1 = 'http://127.0.0.1:9090/wms/associate/updateScreenWithoutWakeUp'
url2 = 'http://127.0.0.1:9090/wms/associate/lightTagsLed/v2'
styleMap_dict = {
     "esl_styleid":51,
    "esl_maptype":591,
    "trolley_styleid":62,
    "trolley_maptype":332,
}
import logging

logger = logging.getLogger(__name__)
# Define the esl_update function as a Celery task
@shared_task
def esl_update_task(mac_address):
    try:
        # Retrieve the WorkTable entry
        logger.info(f"Task dispatched for MAC address: {mac_address}")
        worktable_entry = WorkTable.objects.filter(tagid=mac_address, status='pending').order_by('stdatetime').first()

        if worktable_entry:
            worktable_entry.status = 'completed'
            worktable_entry.eddatetime = timezone.now()
            worktable_entry.save()
        

        # Handle pending data queue using Redis
        pending_queue_key = f'pending_data_queue:{mac_address}'
        queue_length = redis_client.llen(pending_queue_key)
        # logger.info(f"Queue length for {mac_address}: {queue_length}")
        # logger.info("pending queue key items ", pending_queue_key)
        
        
        if queue_length :

            queue_items = redis_client.lrange(pending_queue_key, 0, -1)
            logger.info(f"Full Redis queue for {pending_queue_key}: {[item.decode('utf-8') for item in redis_client.lrange(pending_queue_key, 0, -1)]}")
            logger.info(f"Redis queue length for pending_queue_key: {len(queue_items)}")
            esl_payload = redis_client.lpop(pending_queue_key)

            if esl_payload is None:
                logger.info(f'No data in Redis queue for MAC xx address: {mac_address}')
                return  # Exit if no payloa
            else:
                esl_payload = json.loads(esl_payload)
                logger.info(f'ESL payload:\n{json.dumps(esl_payload, indent=2)}')

                # Make the POST request with the ESL payload
                response = requests.post(url1, json=[esl_payload])
                if response.status_code == 200:
                    logger.info(f'Data posted successfully for MAC address: {mac_address}')
                    logger.info(f"queue length in tasks {queue_length} ")
                   
                else:
                    logger.info(f'Failed to post data for MAC address: {mac_address}, Status Code: {response.status_code}, Response: {response.text}')
        else:
            
            # payload to turn off the light 
            latest_entry = WorkTable.objects.filter(tagid=mac_address, status='completed').order_by('-eddatetime').first()
    
            if latest_entry:
                turnoff_led = [{
                    "mac": mac_address,
                    "mappingtype": styleMap_dict['esl_maptype'],
                    "Part No.": latest_entry.partno,
                    "DESC": latest_entry.partdesc,
                    "QTY": latest_entry.qty,
                    "ledstate": "0",
                    "ledrgb": "0",
                    "outtime": "0",
                    "styleid": styleMap_dict['esl_styleid'],
                    "qrcode": "",
                }]
            # response = requests.post(url2, json=turnoff_led)
            response = requests.post(url2, json=turnoff_led)
            response.raise_for_status()
            logger.info(f'No data in pending_data_queue for yy MAC address: {mac_address}')
            logger.info(f"[ESL_TASK] ESL LED turned off for MAC {mac_address}")
            


        # Orders the filtered results by eddatetime in descending order and retrieves the first entry
        latest_completed_worktable = WorkTable.objects.filter(tagid=mac_address, status='completed').order_by('-eddatetime').first()
        if latest_completed_worktable:
            # Check the ASN of the updated worktable entry
            asn = latest_completed_worktable.asn

        # Check all WorkTable entries related to the ASN
            related_worktables = WorkTable.objects.filter(asn=asn)
            all_completed = all(entry.status == 'completed' for entry in related_worktables)
            if all_completed:
                
                # Update the AsnSchedule status to 'completed'
                asn_schedule = AsnSchedule.objects.filter(asn_no=asn).first()
                if asn_schedule:
                    asn_schedule.selection_status = 'completed'
                    asn_schedule.end_time = timezone.now()
                    asn_schedule.save()

                # Update the trolley status to 'completed' if matched with the ASN
                matching_trolleys = trolley_data.objects.filter(asn_num=asn)
                for trolley in matching_trolleys:
                    trolley.trolley_picking_status = 'completed'
                    trolley.save()

                    # Form the payload and post it
                    trolley_payload = [{
                        "mac": trolley.mac,
                        "STATUS": trolley.trolley_picking_status,
                        "mappingtype": styleMap_dict['trolley_maptype'],
                        "styleid": styleMap_dict['trolley_styleid'],
                        "qrcode": asn_schedule.trqr,
                        "MODEL": asn_schedule.model,
                        "VC": asn_schedule.vc_no,
                        "ASN": asn_schedule.asn_no + ".",
                        "TROLLEY NO.": asn_schedule.trqr,
                        "ledrgb": trolley.color,
                        "ledstate": "1",
                        "outtime": "3"
                    }]
                    if trolley.trolley_picking_status == 'completed':

                        response = requests.post(url1, json=trolley_payload)
                        response.raise_for_status()

                        trolley.asn_num = None
                        trolley.save()
                else:
                    logger.info(f'All worktable entry for this MAC address are not completed: {mac_address}')
        else:
            logger.info(f'No completed worktable entry found for MAC address: {mac_address}')

    except (WorkTable.DoesNotExist, AsnSchedule.DoesNotExist, trolley_data.DoesNotExist) as e:
        logger.info(f'Exception occurred: {e}')
    except requests.exceptions.RequestException as e:
        logger.info(f'Request to external service failed: {e}')
