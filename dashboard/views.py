from django.shortcuts import render ,  redirect
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import vc_n_asn, VcMaster, VcDatabase, EslPart, AsnSchedule, WorkTable, trolley_data, buffer
import requests
from django.contrib import messages
from django.utils import timezone
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Count, Exists, OuterRef, Q
import json
from itertools import cycle
from django.template.loader import render_to_string
from django.http import HttpResponseBadRequest
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from collections import defaultdict
import openpyxl
from django.core.files.storage import FileSystemStorage
from django.views.decorators.http import require_http_methods
from django.db import transaction
import os
from datetime import datetime
import pyodbc
import redis

# Initialize Redis connection
# Set up a Redis connection pool
# Initialize Redis client
redis_client = redis.StrictRedis(host='localhost', port=6380, db=0)

# Initialize an in-memory queue
# pending_data_queue = defaultdict(list)

url1 = 'http://127.0.0.1:9090/wms/associate/updateScreen'
styleMap_dict = {
     "esl_styleid":51,
    "esl_maptype":591,
    # "trolley_styleid":50,
    # "trolley_maptype":412,
     "trolley_styleid":62,
    "trolley_maptype":332,
}
# Assuming your trolley model is `Trolley`

# Define a list of queue colors
seven_queue = ["ff00", "00ffff", "ff", "ff0000", "ff00ff", "ffffff", "ffff00"]

# Function to display the color code
def display_color():
    # Get the first color code from the list
    color_code = seven_queue.pop(0)

    # Add the color code back to the end of the list
    seven_queue.append(color_code)

    # Return the color code
    return color_code


global vc_number
posted_vc = None

from django.contrib.messages import get_messages


@csrf_exempt
def get_messages_view(request):
    storage = get_messages(request)
    messages = [{'level': message.level, 'message': message.message} for message in storage]
    return JsonResponse({'messages': messages})

@csrf_exempt
def get_combined_data(request):
    qr_data = request.POST.get('qr_data')
    vc_n_asn_data = vc_n_asn.objects.all()
    combined_data = []
    print('combined Data:', qr_data)
    for entry in vc_n_asn_data:
        vc_number = entry.vcn
        asn_number = entry.asnn
        matching_models = VcMaster.objects.filter(vcnumber=vc_number)

        if matching_models.exists():
            model_info = matching_models.first().model
        else:
            model_info = 'No matching model found'

        data_entry = {
            'vc_number': vc_number,
            'asn_number': asn_number,
            'model': model_info,
            'trolley_qr': qr_data,
        }
        combined_data.append(data_entry)
        kitting_in_process_data = [entry for entry in combined_data if entry['vc_number'] == posted_vc]
        print('psted_vc', posted_vc)
    return JsonResponse({'combined_data': combined_data, 'kitting_in_process_data': kitting_in_process_data})


from django.db.models import OuterRef, Subquery
from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import render
@csrf_exempt
def picking_plan(request):
    global posted_vc

    # Subquery to fetch the model for a VC number
    vc_master_subquery = VcMaster.objects.filter(vcnumber=OuterRef('vcn')).values('model')[:1]

    # Annotate vc_n_asn with the model from VcMaster and exclude `posted_vc`
    vc_n_asn_data = (
        vc_n_asn.objects.order_by('-schedule_date_time')
        .exclude(status=1)  
        .annotate(model=Subquery(vc_master_subquery))[:75]
    )

    # Transform data for the frontend
    combined_data = [
        {
            'vc_number': entry.vcn,
            'asn_number': entry.asnn,
            'model': entry.model or 'No matching model found',
            'plan_date': entry.schedule_date_time.date(),
            'schedule_time': entry.schedule_date_time.strftime('%Y-%m-%d %H:%M:%S.%f'),
            'status':entry.status

           # 'schedule_time': datetime.strftime(entry.schedule_date_time, '%c'),
        }
        for entry in vc_n_asn_data
    ]

    # Paginate the combined data
    paginator = Paginator(combined_data, 15)
    page_number = request.GET.get('page', 1)
    try:
        page = paginator.page(page_number)
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = paginator.page(paginator.num_pages)

    return render(request, 'pick_plan.html', {'page': page})



from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.http import JsonResponse
import requests

@csrf_exempt
@require_POST
def daily_jhh(request):
    try:
        # Fetch all tagid values from EslPart
        esl_parts = EslPart.objects.all()
        jhh_data_list = []

        for part in esl_parts:
            # Create a payload dictionary for each tag
            payload = {
                "mac": part.tagid,
                "lednum": 1,
                "timeout": 60,
                "styleid": 60,
                "ledrgb": "ff00",
                "ledmode": "1",
            }
            jhh_data_list.append(payload)

        # Define the URL to post to
        urljhh = "http://127.0.0.1:9090/wms/associate/lightTagsLed/v2"

        # Add timeout and better error handling
        try:
            response = requests.post(urljhh, json=jhh_data_list, timeout=30)

            # Check if response is JSON
            try:
                response_data = response.json()
            except ValueError:
                # If response is not JSON, it might be HTML error page
                return JsonResponse({
                    "success": False,
                    "message": f"Server returned HTML instead of JSON. Status: {response.status_code}",
                    "response_text": response.text[:500]  # First 500 chars
                }, status=500)

            response.raise_for_status()  # This will raise an exception for bad status codes (4xx or 5xx)

            print("Payload posted successfully:", response.text)
            return JsonResponse({
                "success": True,
                "message": "Payload posted successfully.",
                "response": response_data
            })

        except requests.exceptions.Timeout:
            return JsonResponse({
                "success": False,
                "message": "Request timeout: The server took too long to respond."
            }, status=504)

        except requests.exceptions.ConnectionError:
            return JsonResponse({
                "success": False,
                "message": "Connection error: Cannot connect to the server."
            }, status=503)

        except requests.exceptions.RequestException as e:
            return JsonResponse({
                "success": False,
                "message": f"Request error: {str(e)}"
            }, status=500)

    except Exception as e:
        # Catch any other unexpected Python errors
        print("An unexpected error occurred:", e)
        return JsonResponse({
            "success": False,
            "message": f"An unexpected error occurred: {str(e)}"
        }, status=500)
# views.py
from .led_cache import led_status_cache
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

# @csrf_exempt
# def led_health_response(request):
#     if request.method == "POST":
#         try:
#             raw_data = request.body.decode("utf-8")
#             data = json.loads(raw_data)
#             mac = data.get("mac")
#             result = data.get("result")

#             # Update cache
#             led_status_cache[mac] = result

#             # Broadcast to WebSocket group
#             channel_layer = get_channel_layer()
#             async_to_sync(channel_layer.group_send)(
#                 "led_status",
#                 {
#                     "type": "led_status_update",
#                     "data": {"mac": mac, "result": result}
#                 }
#             )

#             return JsonResponse({"status": "success", "message": "Callback received"}, status=200)
#         except json.JSONDecodeError as e:
#             return JsonResponse({"status": "error", "message": "Invalid JSON format"}, status=400)
#     return JsonResponse({"status": "error", "message": "Invalid request method"}, status=405) 

# views.py
from .led_cache import led_status_cache
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

@csrf_exempt
def led_health_response(request):
    if request.method == "POST":
        try:
            raw_data = request.body.decode("utf-8")
            data = json.loads(raw_data)
            mac = data.get("mac")
            result = data.get("result")

            # Update cache
            led_status_cache[mac] = result

            # Broadcast to WebSocket group
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                "led_status",
                {
                    "type": "led_status_update",
                    "data": {"mac": mac, "result": result}
                }
            )

            return JsonResponse({"status": "success", "message": "Callback received"}, status=200)
        except json.JSONDecodeError as e:
            return JsonResponse({"status": "error", "message": "Invalid JSON format"}, status=400)
    return JsonResponse({"status": "error", "message": "Invalid request method"}, status=405)

def prepare_data_list(vc_number , vc_data_list , qr_data): 
    data_list = []
    vc_color_mapping = {}
    vc_color = vc_color_mapping.get(vc_number)
    if not vc_color:
        vc_color = display_color()
        vc_color_mapping[vc_number] = vc_color

    for vc_data in vc_data_list:
        part_number = vc_data.part_no
        try:
            esl_data = EslPart.objects.get(partno=part_number)
            data_list.append({
                "mac": esl_data.tagid,
                "mappingtype": styleMap_dict['esl_maptype'],
                "Part No.": part_number,
                "DESC": vc_data.part_desc,
                "QTY": vc_data.quantity,
                "ledstate": "0",
                "ledrgb": vc_color,
                "outtime": "0",
                "styleid": styleMap_dict['esl_styleid'],
                "qrcode": qr_data,# change this with matching trolley
            })
            print("datalist lenght",len(data_list))
        except EslPart.DoesNotExist:
            pass
    return data_list, vc_color



@csrf_exempt
@transaction.atomic
def get_Payload_Data(request):
    # profiler = Profiler()
    # profiler.start()
    global posted_vc
    global vc_number
    global dt

    if request.method == 'POST':
        qr_data = request.POST.get('qr_data')
        print(qr_data)

        if qr_data is None:
            vc_number = request.POST.get('vc_number')
            d = request.POST.get('date')
            t = request.POST.get('time')
            print(d+t)

            dt = datetime.strptime(t, "%Y-%m-%d %H:%M:%S.%f")
           # dt = datetime.strptime(t, "%c")
            print('VCNUMBER', vc_number, 'dt', dt)

          

        try:
            if trolley_data.objects.filter(trolley_picking_status="pending").count() >= 7:
                return JsonResponse({'error': 'All trolleys are currently engaged'}, status=400)

            matching_trolley = trolley_data.objects.filter(trolley_code=qr_data).first()
            if matching_trolley and matching_trolley.trolley_picking_status == "pending":
                return JsonResponse({'error': 'This trolley is already engaged'}, status=400)
            if not matching_trolley:
                return JsonResponse({'error': 'Invalid QR data or Trolley code'}, status=404)

            vc_data_list = VcDatabase.objects.filter(vc_no=vc_number)
            data_list, vc_color = prepare_data_list(vc_number, vc_data_list, qr_data)
            print('datalist', data_list, qr_data, vc_number)

            if data_list and qr_data:
                if not WorkTable.objects.all().exists():
                    # No entries in WorkTable, post data directly
                    response = requests.post(url1, json=data_list)
                    response.raise_for_status()
                    if not response.ok:
                        return JsonResponse({'error': 'Failed to post data'}, status=500)

                    posted_vc = vc_number
                    asn_number, model_info = get_vc_details(posted_vc)

                    if not asn_number and not model_info:
                        return JsonResponse({'error': 'No ASN or model description found'}, status=404)

                    asn_schedule_created = create_asn_schedule(vc_number, asn_number, model_info, qr_data, vc_color)

                    if asn_schedule_created:
                        update_trolley_status(qr_data, asn_number, vc_color, model_info)
                    else:
                        return JsonResponse({'error': 'ASN Schedule not created'}, status=500)

                    create_worktable_entries(data_list, asn_number, vc_color)

                else:
                    pending_items = []
                    completed_items = []
                    processed_macs = set()

                    # Loop through each item in the data_list
                    for item in data_list:
                        mac = item['mac']

                        # Query the WorkTable for entries with the current MAC address
                        worktable_entries = WorkTable.objects.filter(tagid=mac).order_by('-stdatetime')
                        if worktable_entries:
                            for entry in worktable_entries:
                                if entry.tagid in processed_macs:
                                    continue

                                if entry.status == 'pending':
                                    pending_items.append(item)

                                    # Add item to Redis-based pending_data_queue
                                    pending_queue_key = f'pending_data_queue:{mac}'
                                    redis_client.rpush(pending_queue_key, json.dumps(item))  # Push item to Redis queue
                                    print("Added to pending_data_queue in Redis", item , pending_queue_key)

                                    processed_macs.add(entry.tagid)
                                    posted_vc = vc_number
                                    try:
                                        vc_n_asn_entry = vc_n_asn.objects.get(schedule_date_time=dt)
                                        asn_number = vc_n_asn_entry.asnn
                                        WorkTable.objects.create(
                                            tagid=item['mac'],
                                            tagcode=item['qrcode'],
                                            tagname=item['mac'],
                                            stdatetime=timezone.now(),
                                            partno=item['Part No.'],
                                            partdesc=item['DESC'],
                                            qty=item['QTY'],
                                            asn=asn_number,
                                            color=vc_color,
                                        )
                                    except vc_n_asn.DoesNotExist:
                                        return JsonResponse({'error': 'VC number not found in vc_n_asn'}, status=404)

                                elif entry.status == 'completed':
                                    completed_items.append(item)
                                    processed_macs.add(entry.tagid)

                        else:
                            # If no worktable entry is found, consider it as completed
                            completed_items.append(item)

                    print('pending items and data list:', len(pending_items) ,len(data_list) )
                    if len(pending_items) == len(data_list):
                        # for tagid, items in pending_data_queue.items():
                            print("All items lie in pending Queue")
                            asn_number, model_info = get_vc_details(posted_vc)
                            if not asn_number and not model_info:
                                return JsonResponse({'error': 'No ASN or model description found'}, status=404)
                            if WorkTable.objects.filter(asn=asn_number, status='pending'):
                                asn_schedule_created = create_asn_schedule(posted_vc, asn_number, model_info, qr_data, vc_color)

                                if asn_schedule_created:
                                    update_trolley_status(qr_data, asn_schedule_created.asn_no, vc_color, asn_schedule_created.model)
                                    return JsonResponse({'error': 'if all items lie in pending_data_queue, trolley posted successfully'})

                    if completed_items:
                        response = requests.post(url1, json=completed_items)
                        response.raise_for_status()
                        posted_vc = vc_number
                        asn_number, model_info = get_vc_details(posted_vc)
                        if not asn_number and not model_info:
                            return JsonResponse({'error': 'No ASN or model description found'}, status=404)

                        asn_schedule_created = create_asn_schedule(posted_vc, asn_number, model_info, qr_data, vc_color)

                        if not asn_schedule_created:
                            return JsonResponse({'error': 'ASN Schedule not created'}, status=500)

                        update_trolley_status(qr_data, asn_schedule_created.asn_no, vc_color, asn_schedule_created.model)

                        create_worktable_entries(completed_items, asn_number, vc_color)
                        # profiler.stop()
                        # print(profiler.output_text(unicode=True, color=True))

                        return JsonResponse({'success': 'Data posted successfully'})
                    else:
                        return JsonResponse({'error': 'Failed to post data'}, status=500)
            else:
                return JsonResponse({'error': 'No matching part numbers found in ESL model'}, status=404)

        except VcDatabase.DoesNotExist:
            return JsonResponse({'error': 'VC number not found'}, status=404)

        return JsonResponse({'error': 'Unhandled request condition'}, status=500)
    else:
        return JsonResponse({'error': 'Invalid request'}, status=400)



def update_trolley_status(qr_data, asn_number, vc_color, model_info):
    try:
        vc_n_asn.objects.filter(schedule_date_time=dt).update(status=1)
        matching_trolley = trolley_data.objects.filter(trolley_code=qr_data).first()
        if matching_trolley:
            matching_trolley.trolley_picking_status = "pending"

            trolley_mac = matching_trolley.mac
            matching_trolley.asn_num = asn_number
            matching_trolley.color = vc_color
            matching_trolley.save()
            trolley_payload = [{
                "mac": trolley_mac, "mappingtype":styleMap_dict['trolley_maptype'], "styleid": styleMap_dict['trolley_styleid'], "qrcode": qr_data,
                "STATUS": "PENDING", "MODEL": model_info,
                "VC": vc_number, "ASN": asn_number,  "TROLLEY NO.":qr_data,
                "ledrgb": vc_color, "ledstate": "0", "outtime": "0"}]

            response = requests.post(url1, json=trolley_payload)
            response.raise_for_status()
            
        else:
            messages.error(requests , 'No matching trolley found')
            return JsonResponse({'error': 'No matching trolley found'}, status=404)
    except:
        messages.error(requests , 'Could not update ASN status in database')
        return JsonResponse({'error': 'Could not update ASN status in database'}, status=404)
    

def get_vc_details(posted_vc):
     try:
          vc_n_asn_entry = vc_n_asn.objects.filter(schedule_date_time=dt).first()
          vc_master_entry = VcMaster.objects.filter(vcnumber=vc_number).first()
          return vc_n_asn_entry.asnn, vc_master_entry.model
     except(vc_n_asn.DoesNotExist, VcMaster.DoesNotExist):
          return None , None
     
    
def create_asn_schedule(vc_number, asn_number, model_info, qr_data, vc_color ):
    return AsnSchedule.objects.create(
         vc_no=vc_number, asn_no=asn_number, model= model_info,
         start_time=timezone.now(), trqr= qr_data, color=vc_color
    )        

def create_worktable_entries(data_list, asn_number, vc_color):
    for item in data_list:
        WorkTable.objects.create(
            tagid=item['mac'],
            tagcode=item['qrcode'],
            tagname=item['mac'],
            stdatetime=timezone.now(),
            partno=item['Part No.'],
            partdesc=item['DESC'],
            qty=item['QTY'],
            asn=asn_number,
            color= vc_color,
        )


    

# def kitting_in_process(request):
#     try:
#         # Subquery to check if there are any entries with pending status for the same ASN number
#         pending_subquery = WorkTable.objects.filter(
#             asn=OuterRef('asn'), status='pending'
#         ).order_by('-stdatetime')
#         #pending_subquery = Subquery(pending_subqueries.values('partno')[:1])

#         # Annotate each ASN number with a flag indicating if any entry has a pending status
#         completed_work_table = WorkTable.objects.annotate(
#             any_pending=Exists(pending_subquery)
#         )

#         # Filter to get only those ASN numbers where all entries are completed and none has a pending status
#         filtered_work_table = completed_work_table.values('asn').annotate(
#             completed_count=Count('id', filter=Q(status='completed')),
#         ).filter(
#             completed_count=Count('id'),
#             any_pending=False,
#         )

#         # Get the distinct ASN numbers from the filtered queryset
#         completed_asn_values = [item['asn'] for item in filtered_work_table]

#         # Filter AsnSchedule objects based on the completed ASN numbers
#         kitting_in_process_data = AsnSchedule.objects.exclude(asn_no__in=completed_asn_values).distinct('asn_no')

#         return render(request, 'kitting_in_process.html', {'kitting_in_process_data': kitting_in_process_data})

#     except AsnSchedule.DoesNotExist:
#         return render(request, 'kitting_in_process.html', {'kitting_in_process_data': None})

from django.db.models import OuterRef, Exists, Count, Q, F, Subquery
from django.shortcuts import render
from django.utils import timezone

def kitting_in_process(request):
    try:
        # -------------------------------
        # STEP 1: Identify completed ASNs from WorkTable
        # -------------------------------
        completed_work_table = WorkTable.objects.values('asn').annotate(
            total_count=Count('id'),
            completed_count=Count('id', filter=Q(status='completed'))
        ).filter(
            total_count=F('completed_count')  # all rows completed
        )

        completed_asn_subquery = completed_work_table.values('asn')

        # -------------------------------
        # STEP 2: Update AsnSchedule automatically
        # -------------------------------
        AsnSchedule.objects.filter(
            asn_no__in=Subquery(completed_asn_subquery)
        ).exclude(
            selection_status='completed'
        ).update(
            selection_status='completed',
            end_time=timezone.now()
        )

        # -------------------------------
        # STEP 3: Subquery for pending detection
        # -------------------------------
        pending_subquery = WorkTable.objects.filter(
            asn=OuterRef('asn'), status='pending'
        )

        # -------------------------------
        # STEP 4: Identify completed WorkTable ASNs (strict)
        # -------------------------------
        completed_work_table = WorkTable.objects.annotate(
            any_pending=Exists(pending_subquery)
        ).values('asn').annotate(
            total_count=Count('id'),
            completed_count=Count('id', filter=Q(status='completed'))
        ).filter(
            total_count=F('completed_count'),
            any_pending=False
        )

        completed_asn_subquery = completed_work_table.values('asn')

        # -------------------------------
        # STEP 5: Get only IN-PROCESS ASNs
        # -------------------------------
        kitting_in_process_data = AsnSchedule.objects.filter(
            (
                Q(asn_no__in=Subquery(completed_asn_subquery)) &
                ~Q(selection_status='completed')
            ) |
            ~Q(asn_no__in=Subquery(completed_asn_subquery))
        ).order_by('asn_no', '-start_time').distinct('asn_no')

        # -------------------------------
        # STEP 6: Render
        # -------------------------------
        return render(request, 'kitting_in_process.html', {
            'kitting_in_process_data': kitting_in_process_data
        })

    except AsnSchedule.DoesNotExist:
        return render(request, 'kitting_in_process.html', {
            'kitting_in_process_data': None
        })
@csrf_exempt
def open_modal(request):
    if request.method == 'POST':
        clicked_asn = request.POST.get('asn_number')

        # Retrieve the relevant data from the database
        open_modal_data = list(WorkTable.objects.filter(asn=clicked_asn).values('partno', 'partdesc', 'tagid','qty', 'status','asn'))

        # Return the data as JSON response
        return JsonResponse(open_modal_data, safe=False)

    # Return a JsonResponse even for GET requests with an empty list
    return JsonResponse([], safe=False)


@csrf_exempt
def render_modal(request):
    if request.method == 'POST':
        data = json.loads(request.POST.get('open_modal_data', '[]'))
        rendered_html = render_to_string('modal.html', {'open_modal_data': data})
        return HttpResponse(rendered_html)
    else:
        return HttpResponseBadRequest('Invalid request method')

from collections import deque
from celery import shared_task

# @require_POST
# @csrf_exempt
# @transaction.atomic
# def enter_key(request):
#     data = json.loads(request.body)
#     print(data)
#     mac=data['mac']
#     new_mac = buffer(mac=mac)
#     new_mac.save()
from dashboard.tasks import esl_update_task
import logging

logger = logging.getLogger(__name__)


from django.views.decorators.csrf import csrf_exempt
from asgiref.sync import sync_to_async

@csrf_exempt
def enter_key(request):
    try:
        data = json.loads(request.body)
        mac = data.get('mac')
        print("pressed mac", mac)

        try:
            esl_update_task.delay(mac)
            logger.info(f"Task dispatched for MAC address: {mac}")
        except Exception as task_error:
            logger.error(f"Failed to dispatch task for MAC address {mac}: {task_error}")

        return JsonResponse({'message': 'MAC address saved and task dispatched'})

    except Exception as e:
        logger.error(f"Error in enter_key view: {e}")
        return JsonResponse({'error': 'An error occurred while processing your request'}, status=500)


def process_mac_address(mac_address):
    try:
        # Update WorkTable entry
        worktable_entry = WorkTable.objects.filter(tagid=mac_address, status='pending').order_by('stdatetime').first()
        if worktable_entry:
            worktable_entry.status = 'completed'
            worktable_entry.eddatetime = timezone.now()
            worktable_entry.save() 

        # Handle pending data queue
        if mac_address in pending_data_queue:
            if pending_data_queue[mac_address]:
                esl_payload = [pending_data_queue[mac_address].pop(0)]
                response = requests.post(url1, json=esl_payload)
                if response.status_code == 200:
                    print(f'Data posted successfully for MAC address: {mac_address}')
                else:
                    print(f'Failed to post data for MAC address: {mac_address}, Status Code: {response.status_code}, Response: {response.text}')
            
        else:
            print(f'No data found for MAC address: {mac_address}')

        # Orders the filtered results by eddatetime in descending order and retrieves the first entry
        latest_completed_worktable = WorkTable.objects.filter(tagid=mac_address, status='completed').order_by('-eddatetime').first()

        if latest_completed_worktable:
            print(latest_completed_worktable)
            # Check the ASN of the updated worktable entry
            asn = latest_completed_worktable.asn

            # Check all WorkTable entries related to the ASN
            if WorkTable.objects.filter(asn=asn, status='completed'):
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
                        "Status": trolley.trolley_picking_status,
                        "mappingtype": styleMap_dict['trolley_maptype'],
                        "styleid": styleMap_dict['trolley_styleid'],
                        "qrcode": asn_schedule.trqr,
                        "MODEL": asn_schedule.model,
                        "VC": asn_schedule.vc_no,
                        "ASN": asn_schedule.asn_no+".",
                        "TROLLEY NO.": asn_schedule.trqr,
                        "ledrgb": trolley.color,
                        "ledstate": "1",
                        "outtime": "3"
                    }]
                    
                    response = requests.post(url1, json=trolley_payload)
                    response.raise_for_status()
                    
                    trolley.asn_num = None
                    trolley.save()
        else:
            print(f'No completed worktable entry found for MAC address: {mac_address}')

    except Exception as e:
        print(f'Exception occurred: {e}')
def completed_kittings(request):
    try:
        # Subquery to check if there are any entries with pending status for the same ASN number
        pending_subquery = WorkTable.objects.filter(
            asn=OuterRef('asn'), status='pending'
        )

        # Annotate each ASN number with a flag indicating if any entry has a pending status
        completed_work_table = WorkTable.objects.annotate(
            any_pending=Exists(pending_subquery)
        )

        # Filter to get only those ASN numbers where all entries are completed and none has a pending status
        filtered_work_table = completed_work_table.values('asn').annotate(
            completed_count=Count('id', filter=Q(status='completed')),
        ).filter(
            completed_count=Count('id'),
            any_pending=False,
        )

        # Get the distinct ASN numbers from the filtered queryset
        completed_asn_values = [item['asn'] for item in filtered_work_table]

        # Filter AsnSchedule objects based on the completed ASN numbers
        #completed_picks = AsnSchedule.objects.filter(asn_no__in=completed_asn_values).distinct('asn_no')
        completed_picks = AsnSchedule.objects.filter(asn_no__in=completed_asn_values).order_by('-start_time')


        return render(request, 'completed_kittings.html', {'completed_picks': completed_picks})

    except AsnSchedule.DoesNotExist:
        # Handle the case where no AsnSchedule objects are found
        return render(request, 'completed_kittings.html', {'completed_picks': None})



# Constants or configuration if needed


@require_POST
@csrf_exempt
@transaction.atomic
def kitting_config(request):
    try:
        data = json.loads(request.body)
        asn_number = data.get('asn_number')

        # Update ASN schedule
        # Original line:
        # asn_schedule = AsnSchedule.objects.filter(asn_no=asn_number).first()

        # Modified to get the ASN with latest start_time:
        #asn_schedule = AsnSchedule.objects.filter(asn_no=asn_number).order_by('-start_time').first()
        asn_schedule = AsnSchedule.objects.select_for_update().filter(
        asn_no=asn_number
        ).exclude(selection_status='completed')\
        .order_by('-start_time').first()
        if not asn_schedule:
            logger.error(f"ASN not found try again: {asn_number}")
            return JsonResponse({'message': 'ASN not found'}, status=404)
        if asn_schedule:
            asn_schedule.selection_status = 'completed'
            asn_schedule.end_time = timezone.now()
            asn_schedule.byPass_status = True  # Assuming you want to set this to True
            asn_schedule.save()

            # Extract trqr from the matched AsnSchedule
            trqr = asn_schedule.trqr

            # Update trolley data
            matching_trolleys = trolley_data.objects.filter(asn_num=asn_number)
            for trolley in matching_trolleys:
                trolley.trolley_picking_status = 'completed'
                trolley.save()

                # Form the payload and post it
                trolley_payload = [{
                    "mac": trolley.mac,
                    "mappingtype": styleMap_dict['trolley_maptype'],
                    "styleid": styleMap_dict['trolley_styleid'],
                    "qrcode": trqr,
                    "STATUS": "Completed",
                    "MODEL": asn_schedule.model,
                    "VC": asn_schedule.vc_no,
                    "ASN": asn_schedule.asn_no + ".",
                    "TROLLEY NO.": trqr,
                    "ledrgb": trolley.color,
                    "ledstate": "1",
                    "outtime": "3"
                }]

                if trolley.trolley_picking_status == 'completed':
                    try:
                        response = requests.post(url1, json=trolley_payload)
                        response.raise_for_status()
                        trolley.asn_num = None
                        trolley.save()
                    except requests.exceptions.RequestException as e:
                        logger.error(f"Trolley update failed for {trolley.mac}: {str(e)}")
                        continue
            # Fetch and update WorkTable entries
            worktable_entries = WorkTable.objects.filter(asn=asn_number, status='pending')
            tagids = list(worktable_entries.values_list('tagid', flat=True))
            worktable_entries.update(status='completed', eddatetime=timezone.now())

            # Process Redis queues
            for tagid in tagids:
                redis_key = f'pending_data_queue:{tagid}'
                if redis_client.exists(redis_key):
                    # Retrieve all items from the current Redis queue
                    queue_items = redis_client.lrange(redis_key, 0, -1)
                    items_to_keep = []

                    for item_json in queue_items:
                        item = json.loads(item_json)

                        # Remove items matching the trqr from the Redis queue
                        if item.get('qrcode') == trqr:
                            print(f"Removing item with matching qrcode {trqr} from Redis queue: {redis_key}")
                        else:
                            items_to_keep.append(item_json)

                    # Remove the current Redis queue and re-add only items to keep
                    redis_client.delete(redis_key)
                    if items_to_keep:
                        redis_client.rpush(redis_key, *items_to_keep)
                        for item in items_to_keep:
                            logger.info(f"Adding back item to Redis queue {redis_key}: {item}")

        return JsonResponse({'message': 'Kitting configuration and trolley updates completed successfully'})

    except (AsnSchedule.DoesNotExist, trolley_data.DoesNotExist) as e:
        return JsonResponse({'message': 'Database error', 'error': str(e)}, status=500)
    except json.JSONDecodeError:
        return JsonResponse({'message': 'Invalid JSON data'}, status=400)
    except Exception as e:
        return JsonResponse({'message': 'Unexpected error occurred', 'error': str(e)}, status=500)

        
    #     if worktable_entries:
    #         # Send payload to each ESL whose WorkTable entry comes under the given ASN
    #         for worktable_entry in worktable_entries:
                
    #             esl_payload = [{
    #                 "mac": worktable_entry.tagid,
    #                 "mappingtype": styleMap_dict['esl_maptype'],
    #                 "styleid": styleMap_dict['esl_styleid'],
    #                 "qrcode": worktable_entry.tagcode,
    #                 "Part No.": worktable_entry.partno,
    #                 "DESC": worktable_entry.partdesc+".",
    #                 "QTY": worktable_entry.qty,
    #                 "ledrgb": worktable_entry.color,
    #                 "ledstate": "1",
    #                 "outtime": "1"
    #             },]
                
                
    #             if worktable_entry.status== 'completed':
    #                 try:
    #                     response = requests.post(url1, json=esl_payload)
    #                     response.raise_for_status()
                       
    #                 except requests.exceptions.RequestException as e:
                        
    #                     return JsonResponse({'message': 'Failed to update ESL data', 'error': str(e)}, status=500)

    #         return JsonResponse({'message': f'ASN:{asn_number} status and related data updated successfully'})
    # except (WorkTable.DoesNotExist, AsnSchedule.DoesNotExist, trolley_data.DoesNotExist) as e:
       
    #     return JsonResponse({'message': 'Error processing ASN', 'error': str(e)}, status=500)
    # except json.JSONDecodeError as e:
        
    #     return JsonResponse({'message': 'Invalid JSON received', 'error': str(e)}, status=400)
    # except Exception as e:
       
    #     return JsonResponse({'message': 'Unexpected error occurred', 'error': str(e)}, status=500)

def asn_input(request):
    return render(request, 'kitting_config.html')

def vc_list(request):
    vcs = EslPart.objects.all()
    vc_masters = VcMaster.objects.all()
    return render(request, 'model_matrix.html', {'vcs': vcs, 'vc_masters': vc_masters})

def Part_VC_Map_Data(request):
    query = request.GET.get('q')  # Retrieve the search query from the URL

    if query:
        # Filter using Q to allow filtering on both part number and part description
        vcs = EslPart.objects.filter(
            Q(partno__icontains=query) | Q(tagid__icontains=query) |Q(part_desc__icontains=query)
        )
    else:
        vcs = EslPart.objects.all()  # Show all results if no search query

    vc_masters = VcMaster.objects.all()  # Fetch vc_masters

    context = {
        'vcs': vcs,  # Pass the filtered or full queryset to the template
        'vc_masters': vc_masters,  # Pass the vc_masters to the template
        'query': query,  # Pass query back to the template for display
    }
    return render(request, "model_matrix/vc_part_map.html", context) 

def add_esl_part_template(request):
    return render(request, 'model_matrix/add_esl.html')   

def add_new_trolley_template(request):
    all_trolley_tags = trolley_data.objects.all()
    return render(request, 'model_matrix/add_new_trolley.html' , {'all_trolley_tags':all_trolley_tags}) 
@csrf_exempt 
def vc_model_mapping_template(request):
    vc_masters = VcMaster.objects.all()
    return render(request, 'model_matrix/vc_model_mapping.html' ,{'vc_masters':vc_masters}) 

def fetch_existing_vc_entries(request):
    part_no = request.GET.get('part_no')
    if part_no:
        existing_vc_entries = VcDatabase.objects.filter(part_no=part_no).values_list('vc_no', flat=True)
        return JsonResponse(list(existing_vc_entries), safe=False)
    
    return JsonResponse([], safe=False)

@csrf_exempt
def get_related_parts(request):
    if request.method == 'POST':
        vc_num = request.POST.get('vc_number')
        all_parts = EslPart.objects.all().values('masterid', 'partno', 'part_desc', 'tagid','quantity')
        related_part_ids = VcDatabase.objects.filter(vc_no=vc_num).values_list('part_no', flat=True)
        print(list(related_part_ids))


        # Add a 'selected' flag for parts related to the given VC number
        parts_data = []
        for part in all_parts:
            is_selected = part["partno"] in related_part_ids
            
            parts_data.append({
                "id": part["masterid"],
                "partno": part["partno"],
                "part_desc": part["part_desc"],
                "tagid": part["tagid"],
                "quantity":part["quantity"],
                "selected": is_selected,
            })


        return JsonResponse({"success": True, "parts": parts_data})
    
    return JsonResponse({"success": False, "message": "Invalid request"}, status=400)


from django.http import JsonResponse
from .models import VcDatabase
@csrf_exempt
def update_vcdatabase(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            checked_entries = data.get("checked", [])
            unchecked_entries = data.get("unchecked", [])
            all_entries = data.get("allList", [])
            # Combine both lists into one 
            
            # Add only new entries for checked items
            for entry in checked_entries:
                vc_no = entry.get("vc_no")
                part_no = entry.get("part_no")
                part_des=entry.get("part_desc")
                qty= entry.get("quantity")
                if not VcDatabase.objects.filter(vc_no=vc_no, part_no=part_no).exists():
                    VcDatabase.objects.create(vc_no=vc_no, part_no=part_no,part_desc=part_des, quantity=qty)

            # Delete only existing entries for unchecked items
            for entry in unchecked_entries:
                vc_no = entry.get("vc_no")
                print('jd',vc_no)
                part_no = entry.get("part_no")
                VcDatabase.objects.filter(vc_no=vc_no, part_no=part_no).delete()
            
            all_entries_of_current_vc  = VcDatabase.objects.filter(vc_no=vc_no)
            print("all entries related to  currrent vc", len(all_entries), len(unchecked_entries))

            return JsonResponse({"success": True, "message": "Database updated successfully!"})

        except Exception as e:
            return JsonResponse({"success": False, "message": str(e)})
    else:
        return JsonResponse({"success": False, "message": "Invalid request method."})


@csrf_exempt
def update_vc(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Invalid request method.'}, status=405)

    # 1. Extract and Validate Input Data
    part_number = request.POST.get('part_number')
    part_desc = request.POST.get('part_desc')
    quantity_raw = request.POST.get('quantity')
    selected_vc_ids = request.POST.getlist('vc_master_id[]')

    if not all([part_number, quantity_raw]):
        messages.error(request, "Part Number and Quantity are required.")
        return redirect('Part_VC_Map_Data')

    try:
        quantity = int(quantity_raw)
    except (ValueError, TypeError):
        messages.error(request, "Invalid quantity format.")
        return redirect('Part_VC_Map_Data')

    try:
        # Use a transaction to ensure database integrity
        with transaction.atomic():
            
            # 2. Prepare Data: Fetch Selected VC Numbers
            # Fetch all needed VcMaster records in a single query
            selected_vcs = VcMaster.objects.filter(id__in=selected_vc_ids)
            selected_vc_numbers = set(selected_vcs.values_list('vcnumber', flat=True))

            # 3. Cleanup: Delete entries not in the new selection
            VcDatabase.objects.filter(part_no=part_number).exclude(vc_no__in=selected_vc_numbers).delete()

            # 4. Sync: Update or Create VcDatabase entries
            # We fetch existing to identify what needs an update vs a create
            existing_vc_nos = set(
                VcDatabase.objects.filter(part_no=part_number, vc_no__in=selected_vc_numbers)
                .values_list('vc_no', flat=True)
            )

            # Update existing records' quantity
            VcDatabase.objects.filter(part_no=part_number, vc_no__in=existing_vc_nos).update(
                quantity=quantity, 
                part_desc=part_desc
            )

            # Create new records (Bulk Create for performance)
            new_vc_nos = selected_vc_numbers - existing_vc_nos
            new_entries = [
                VcDatabase(
                    vc_no=vc_no,
                    part_no=part_number,
                    part_desc=part_desc,
                    quantity=quantity
                ) for vc_no in new_vc_nos
            ]
            VcDatabase.objects.bulk_create(new_entries)

            # 5. Sync EslPart Table
            EslPart.objects.update_or_create(
                partno=part_number,
                defaults={'quantity': quantity}
            )

        messages.success(request, 'VC entries and ESL Part updated successfully.')
        return redirect('Part_VC_Map_Data')

    except Exception as e:
        # Logic errors or DB connection issues
        messages.error(request, f'Critical Error: {str(e)}')
        return redirect('Part_VC_Map_Data')
    
def edit_vc(request, id):
    vc = get_object_or_404(VcDatabase, id=id)
    if request.method == "POST":
        form = VcDatabaseForm(request.POST, instance=vc)
        if form.is_valid():
            form.save()
            return redirect('vc_list')
    else:
        form = VcDatabaseForm(instance=vc)
    return render(request, 'edit_vc.html', {'form': form})
def edit_vc(request, id):
    vc = get_object_or_404(VcDatabase, id=id)
    if request.method == "POST":
        form = VcDatabaseForm(request.POST, instance=vc)
        if form.is_valid():
            form.save()
            return redirect('vc_list')
    else:
        form = VcDatabaseForm(instance=vc)
    return render(request, 'edit_vc.html', {'form': form})

def delete_vc(request, part_no):
    try:
        esl_part = EslPart.objects.get(partno=part_no)
        if esl_part:
            esl_part.delete()
            return redirect('vc_list')
        return JsonResponse({'message': f'Part number {part_no} deleted from EslPart.'},status=204)
    except EslPart.DoesNotExist:
        return JsonResponse({'error': f'Part number {part_no} not found in EslPart.'}, status=404)
    
import logging
from django.core.files.storage import FileSystemStorage
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
import openpyxl
from .models import VcDatabase

logger = logging.getLogger(__name__)

@csrf_exempt
def add_esl_part(request):
    if request.method == 'POST':
        try:
            part_no = request.POST.get('part_no')
            tag_mac = request.POST.get('tagId')
            part_desc = request.POST.get('part_desc')
            quantity = request.POST.get('quantity')

           
            if not part_no or not part_desc or not quantity:
                print("Missing fields")  # Debugging statement
                return JsonResponse({'success': False, 'message': 'All fields are required.'})
            
            if  EslPart.objects.filter(tagid=tag_mac).exists() or \
                EslPart.objects.filter(partno=part_no).exists() or \
                EslPart.objects.filter(part_desc=part_desc).exists():
                print("Entry already exists")  # Debugging statement
                return JsonResponse({'success': False, 'message': 'An entry already exists with the same parameter.'})
           

            EslPart.objects.create(
                   # Adjust as needed
                partno=part_no,
                part_desc=part_desc,
                tagid = tag_mac,
                quantity=quantity
            )

            return JsonResponse({'success': True, 'message': 'ESL Part added successfully.'})

        except Exception as e:
            return JsonResponse({'success': False, 'message': f'Error: {e}'})

    return JsonResponse({'success': False, 'message': 'Invalid request method.'})

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from openpyxl import load_workbook

import pandas as pd
@csrf_exempt
def upload_esl_excel(request):
    if request.method == 'POST' and request.FILES.get('excel_file'):
        excel_file = request.FILES['excel_file']

        # Read the Excel file
        try:
            df = pd.read_excel(excel_file)
        except Exception as e:
            return JsonResponse({'success': False, 'message': f'Error reading Excel file: {str(e)}'})

        required_columns = ['part_no', 'tagId', 'part_desc', 'quantity']
        if not all(column in df.columns for column in required_columns):
            return JsonResponse({'success': False, 'message': 'Excel file must contain part_no, tagId, part_desc, and quantity columns'})

        skipped_entries = []
        for index, row in df.iterrows():
            part_no = row['part_no']
            tag_id = row['tagId']
            part_desc = row['part_desc']
            quantity = row['quantity']

            # Check if any of the fields (except quantity) match in the database
            if  EslPart.objects.filter(partno=part_no).exists() or \
               EslPart.objects.filter(tagid=tag_id).exists() :
                skipped_entries.append(row.to_dict())
                messages.error(request , "item added succesfully but some item already exists with same data")
                
                continue

            # Add the ESL part to the database
            EslPart.objects.create(
                partno=part_no,
                tagid=tag_id,
                part_desc=part_desc,
                quantity=quantity
            )

        if skipped_entries:
            message = f'Some entries were not added because they already exist in the database: {skipped_entries}'
        else:
            message = 'All entries were added successfully.'
        messages.success(request , "items added to DB successfully.")
        return JsonResponse({'success': True, 'message': message})

    return JsonResponse({'success': False, 'message': 'Invalid request method or no file uploaded'})


@csrf_exempt
@require_http_methods(["POST"])
def upload_excel(request):
    if request.method == "POST" and request.FILES.get('excel_file'):
        try:
            excel_file = request.FILES['excel_file']
            fs = FileSystemStorage()
            filename = fs.save(excel_file.name, excel_file)
            file_path = fs.path(filename)

            wb = openpyxl.load_workbook(file_path)
            sheet = wb.active

            for row in sheet.iter_rows(min_row=2, values_only=True):  # Assuming the first row is the header
                try:
                    vc_no, side, master_id, part_no, part_desc, quantity = row
                    logger.info(f"Processing row: {row}")  # Log the row being processed
                    existing_entries = VcDatabase.objects.filter(vc_no=vc_no, part_no=part_no)
                    if not existing_entries:
                        created= VcDatabase.objects.create(
                            part_no=part_no,
                            vc_no=vc_no,
                            side=side,
                            part_desc=part_desc,
                            quantity=quantity
                        )
                        logger.info(f"Created new entry for part_no: {part_no}, vc_no: {vc_no}")

                        if created:
                            logger.info(f"Created new entry for part_no: {part_no}")
                        else:
                            logger.info(f"Updated existing entry for part_no: {part_no}")

                except ValueError as e:
                    logger.error(f"ValueError processing row {row}: {e}")
                    continue  # Skip the row if there's a value error
                except Exception as e:
                    logger.error(f"Error processing row {row}: {e}")
                    continue  # Skip the row if there's any other error
            

            return JsonResponse({'success': True, 'message': 'Excel file processed successfully.'})

        except Exception as e:
            logger.error(f"Error processing the uploaded file: {e}")
            return JsonResponse({'success': False, 'message': f'There was an error processing the uploaded file: {e}'})

    return JsonResponse({'success': False, 'message': 'No file uploaded.'})


from django.shortcuts import render, redirect
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.forms import UserCreationForm
from .forms import SignUpForm, LoginForm

def user_register(request):
    if request.method == 'POST':
        form = SignUpForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your account has been created successfully.')
            return redirect('/')
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = SignUpForm()
    return render(request, 'user_register.html', {'form': form})
def user_login(request):
    if request.method == 'POST':
        form = LoginForm(data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect('/')
        else:
            messages.error(request, 'Invalid username or password.')
    else:
        form = LoginForm()
    
    return render(request, 'user_login.html', {'form': form})

def user_logout(request):
    logout(request)
    return redirect('')

def download_sample_excel(request):
    filepath = os.path.join(os.path.dirname(__file__), 'sample.xlsx')
    with open(filepath, 'rb') as file:
        response = HttpResponse(file.read(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename=sample.xlsx'
        return response

@require_http_methods(["DELETE"])
@csrf_exempt
def delete_vc_master(request, id):
    try:
        vc_master = VcMaster.objects.get(id=id)
        vc_num=vc_master.vcnumber
        # Delete related VC entries
        VcDatabase.objects.filter(vc_no=vc_num).delete()
        # Delete the VC master entry
        vc_master.delete()
        return JsonResponse({'success': True})
    except VcMaster.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'VC Master entry not found.'})
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)})
def add_vc_master(request):
    if request.method == 'POST':
        data = json.loads(request.body)
        vcnumber = data.get('vcnumber')
        model = data.get('model')
        if vcnumber and model:
            new_vc_master = VcMaster(vcnumber=vcnumber, model=model)
            new_vc_master.save()
            return JsonResponse({'success': True, 'id': new_vc_master.id})
        else:
            return JsonResponse({'success': False}, status=400)

def add_trolley_esl(request):
    if request.method == 'POST':
        mac = request.POST.get('mac')
        trolley_code = request.POST.get('trolley_code')
        asn_num = request.POST.get('asn_num')
        color = request.POST.get('color')
        trolley_picking_status = request.POST.get('trolley_picking_status')

        try:
            trolley_data.objects.create(
                mac=mac,
                trolley_code=trolley_code,
                asn_num=asn_num,
                color=color,
                trolley_picking_status=trolley_picking_status
            )
            return JsonResponse({'success': True, 'message': 'Trolley ESL added successfully.'})
        except Exception as e:
            return JsonResponse({'success': False, 'message': f'Error adding Trolley ESL: {e}'})
    return JsonResponse({'success': False, 'message': 'Invalid request method.'})

from django.shortcuts import get_object_or_404
@csrf_exempt
def delete_trolley_esl(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            trolley_id = data.get('id')
            trolley = get_object_or_404(trolley_data, id=trolley_id)
            trolley.delete()
            return JsonResponse({'success': True})
        except Exception as e:
            return JsonResponse({'success': False, 'message': str(e)})
    
    return JsonResponse({'success': False, 'message': 'Invalid request'})



def base_model_matrix(request):
    return render(request ,"model_matrix/base_model_matrix.html") 


@csrf_exempt
def callback_view(request):
    if request.method == "POST":
        try:
            raw_data = request.body.decode("utf-8")
            logger.info(f"Received callback data: {raw_data}")  # Log raw data

            # Log headers for debugging
            logger.info(f"Request headers: {request.headers}")

            data = json.loads(raw_data)
            logger.info(f"Parsed callback data: {data}")  # Log parsed data
            print(data)  # Print data to console for debugging
            #Extract mac and reult from data
            mac = data.get("mac")
            result = data.get("result")
            print(mac, "result:", result)

            return JsonResponse({"status": "success", "message": "Callback received"}, status=200)
        
        except json.JSONDecodeError as e:
            logger.error(f"JSON Decode Error: {e}")
            return JsonResponse({"status": "error", "message": "Invalid JSON format"}, status=400)

    logger.warning(f"Invalid request method: {request.method}")
    return JsonResponse({"status": "error", "message": "Invalid request method"}, status=405)


import pandas as pd
from django.http import HttpResponse
from django.db.utils import OperationalError
from openpyxl.utils.exceptions import InvalidFileException
from .models import VcDatabase

def export_vcdatabase_excel(request, vc_number=None):
    try:
        # If a vc_number is provided, filter by it; otherwise, get all records
        if vc_number:
            queryset = VcDatabase.objects.filter(vc_no=vc_number).values()
        else:
            queryset = VcDatabase.objects.all().values()

        # Check if the queryset is empty
        if not queryset:
            return HttpResponse("No data available to export.", status=404)

        # Create a DataFrame from the queryset
        df = pd.DataFrame(list(queryset))

    except OperationalError:
        return HttpResponse("Database error: Could not retrieve data.", status=500)
    except Exception as e:
        return HttpResponse(f"An unexpected error occurred during data retrieval: {e}", status=500)

    try:
        # Prepare the HTTP response for the Excel file
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        # Dynamic filename depending on whether it's all data or a single vc_number
        if vc_number:
            response['Content-Disposition'] = f'attachment; filename={vc_number}_data.xlsx'
        else:
            response['Content-Disposition'] = 'attachment; filename=vc_database.xlsx'

        # Write DataFrame to Excel
        with pd.ExcelWriter(response, engine='openpyxl') as writer:
            df.to_excel(writer, index=False)

        return response

    except InvalidFileException:
        return HttpResponse("Error generating the Excel file.", status=500)
    except Exception as e:
        return HttpResponse(f"An unexpected error occurred during file generation: {e}", status=500)



