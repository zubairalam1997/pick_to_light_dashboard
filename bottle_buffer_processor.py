from bottle import Bottle, request, response, run
import os
import django

# Specify your Django settings module
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'kitting_dash.settings')  # Replace with the correct path to your settings file

# Setup Django
django.setup()

# Import your models after setting up Django
from dashboard.models import buffer
from dashboard.views import esl_update

app = Bottle()
@app.post('/enter-key/')
def enter_key():
    try:
        # Adjust content type check to allow for charset information
        if 'application/json' not in request.content_type:
            response.status = 400
            return {'error': 'Invalid content type. Expected application/json'}

        data = request.json  # Automatically parses JSON from the request body
        print(f"Received data: {data}")


        # Extract MAC address and result from the received dictionary
        mac = data.get('mac')
        result = data.get('result')

        if not mac:
            response.status = 400
            return {'error': 'MAC address is required'}
        if result is None:  # Check if the result is explicitly provided
            response.status = 400
            return {'error': 'Result is required'}

        # Process the MAC address and result
        new_mac = buffer(mac=mac)  # Assuming your model has a 'result' field
        new_mac.save()  # Save to the database
        print(f"MAC address {mac} with result {result} saved to buffer.")
        esl_update(mac) 
        print("esl_update() called successfully")
        # Return success response
        return {'message': 'MAC address and result saved successfully'}
    
    except Exception as e:
        print(f"Error: {e}")
        response.status = 500
        return {'error': 'An error occurred while processing your request'}


# Run the server
if __name__ == "__main__":
    app.run(host='192.168.1.198', port=8080, debug=True)
