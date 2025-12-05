import json
import base64
import boto3
import os

def handler(event, context):
    """
    This function is triggered by a Kinesis Firehose in the public partition.
    It retrieves temporary credentials from Secrets Manager, which were manually
    generated from the IAM User in the GovCloud partition. It then uses these
    credentials to put the log objects into the central S3 bucket in GovCloud.
    """
    secrets_manager = boto3.client('secretsmanager')
    secret_name = os.environ['SECRET_NAME']
    
    try:
        # Retrieve the IAM user credentials from Secrets Manager
        secret_value = secrets_manager.get_secret_value(SecretId=secret_name)
        credentials = json.loads(secret_value['SecretString'])
        
        # Create an S3 client for the GovCloud region using the retrieved credentials
        s3_gov = boto3.client(
            's3',
            aws_access_key_id=credentials['AccessKeyId'],
            aws_secret_access_key=credentials['SecretAccessKey'],
            region_name=os.environ['GOVCLOUD_REGION']
        )
        
        bucket_name = os.environ['GOVCLOUD_BUCKET']
        
        records_to_reingest = []
        
        for record in event['records']:
            try:
                # Decode the log data
                payload = base64.b64decode(record['data'])
                
                # Create a unique object key for S3
                # Example: public-logs/request-id-record-id.log
                key = f"public-logs/{context.aws_request_id}-{record['recordId']}.log"
                
                # Put the log object into the GovCloud S3 bucket
                s3_gov.put_object(
                    Bucket=bucket_name,
                    Key=key,
                    Body=payload
                )
            except Exception as e:
                print(f"Error processing record {record['recordId']}: {e}")
                # If processing a single record fails, add it to the list of records to be re-ingested
                records_to_reingest.append({
                    'recordId': record['recordId'],
                    'result': 'DeliveryFailed',
                    'data': record['data'] # Include the original data for redelivery
                })

    except Exception as e:
        print(f"Error retrieving secrets or initializing clients: {e}")
        # If we can't get secrets, all records will fail.
        # Return all records for redelivery by Firehose.
        return {
            'records': [
                {
                    'recordId': rec['recordId'],
                    'result': 'DeliveryFailed'
                } for rec in event['records']
            ]
        }

    # Prepare the final result for Firehose
    if records_to_reingest:
        # If some records failed, return them for redelivery
        return {'records': records_to_reingest}
    else:
        # If all records succeeded
        return {
            'records': [
                {
                    'recordId': rec['recordId'],
                    'result': 'Ok'
                } for rec in event['records']
            ]
        }
