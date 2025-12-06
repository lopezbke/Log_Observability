import os
import json
import boto3
import time
import gzip
from datetime import datetime, timedelta, timezone

ssm_client = boto3.client('ssm')
sts_client = boto3.client('sts')

# --- Environment Variables ---
SOURCE_ROLE_TO_ASSUME_ARN_TEMPLATE = os.environ['SOURCE_ROLE_TO_ASSUME_ARN_TEMPLATE']
DESTINATION_BUCKET = os.environ['DESTINATION_BUCKET']
STATE_SSM_PARAMETER_NAME = os.environ['STATE_SSM_PARAMETER_NAME']
LOG_GROUP_NAMES = os.environ['LOG_GROUP_NAMES']
SOURCE_ACCOUNT_IDS = os.environ['SOURCE_ACCOUNT_IDS'].split(',')
LOG_QUERY = os.environ['LOG_QUERY']
PARTITION_PREFIX = os.environ['PARTITION_PREFIX']  # 'govcloud' or 'public'

# Optional variables for the public partition
GOVCLOUD_REGION = os.environ.get('GOVCLOUD_REGION')
SECRET_NAME = os.environ.get('SECRET_NAME')

SCHEDULE_INTERVAL_MINUTES = int(
    os.environ.get('SCHEDULE_INTERVAL_MINUTES', '60'))

# Cached S3 client
s3_client = None


def get_s3_client():
    """
    Factory function to get the appropriate S3 client.
    If PARTITION_PREFIX is 'public', it creates a cross-partition client.
    Otherwise, it uses the default client from the execution role.
    """
    global s3_client
    if s3_client:
        return s3_client

    if PARTITION_PREFIX == 'public':
        print("Creating cross-partition S3 client using Secrets Manager...")
        secretsmanager_client = boto3.client('secretsmanager')
        secret_value = secretsmanager_client.get_secret_value(
            SecretId=SECRET_NAME)
        credentials = json.loads(secret_value['SecretString'])
        s3_client = boto3.client(
            's3',
            aws_access_key_id=credentials['AccessKeyId'],
            aws_secret_access_key=credentials['SecretAccessKey'],
            region_name=GOVCLOUD_REGION
        )
    else:
        print("Creating default S3 client from execution role.")
        s3_client = boto3.client('s3')

    return s3_client


def get_start_time():
    """Retrieves the start time from SSM Parameter Store."""
    try:
        parameter = ssm_client.get_parameter(Name=STATE_SSM_PARAMETER_NAME)
        return int(parameter['Parameter']['Value'])
    except ssm_client.exceptions.ParameterNotFound:
        print(
            f"SSM Parameter '{STATE_SSM_PARAMETER_NAME}' not found. Defaulting to last {SCHEDULE_INTERVAL_MINUTES} minutes.")
        return int((datetime.now(timezone.utc) - timedelta(minutes=SCHEDULE_INTERVAL_MINUTES)).timestamp())


def update_start_time(timestamp):
    """Updates the SSM Parameter with the new timestamp."""
    print(
        f"Updating SSM Parameter '{STATE_SSM_PARAMETER_NAME}' to {timestamp}")
    ssm_client.put_parameter(
        Name=STATE_SSM_PARAMETER_NAME,
        Value=str(timestamp),
        Type='String',
        Overwrite=True
    )


def run_query(log_group_name, start_time, end_time, source_logs_client):
    """Starts a CloudWatch Logs Insights query and waits for it to complete."""
    print(
        f"Starting query for {log_group_name} from {datetime.fromtimestamp(start_time)} to {datetime.fromtimestamp(end_time)}")
    start_query_response = source_logs_client.start_query(
        logGroupName=log_group_name,
        startTime=start_time,
        endTime=end_time,
        queryString=LOG_QUERY,
        limit=10000
    )
    query_id = start_query_response['queryId']

    status = 'Running'
    while status in ['Running', 'Scheduled']:
        time.sleep(2)
        response = source_logs_client.get_query_results(queryId=query_id)
        status = response['status']
        if status == 'Failed':
            raise Exception(f"Query failed for log group {log_group_name}")

    return response['results']


def write_to_s3(log_group_name, results):
    """Writes the query results to S3 with Hive-style partitioning."""
    if not results:
        print(f"No results for {log_group_name}. Skipping S3 write.")
        return

    s3_client_to_use = get_s3_client()

    now = datetime.now(timezone.utc)
    year, month, day, hour = now.strftime('%Y'), now.strftime(
        '%m'), now.strftime('%d'), now.strftime('%H')
    s3_log_group_name = log_group_name.strip('/').replace('/', '-')

    s3_key = (
        f"{PARTITION_PREFIX}/loggroup_name={s3_log_group_name}/year={year}/month={month}/day={day}/hour={hour}/"
        f"{now.strftime('%M-%S')}-{int(now.timestamp())}.json.gz"
    )

    log_data = "\n".join([json.dumps(res) for res in results])
    compressed_log_data = gzip.compress(log_data.encode('utf-8'))

    print(
        f"Writing {len(results)} records to s3://{DESTINATION_BUCKET}/{s3_key}")
    s3_client_to_use.put_object(
        Bucket=DESTINATION_BUCKET,
        Key=s3_key,
        Body=compressed_log_data,
        ContentType='application/json',
        ContentEncoding='gzip'
    )


def handler(event, context):
    """Main Lambda handler."""
    start_time = get_start_time()
    end_time = int(datetime.now(timezone.utc).timestamp())

    if 'backfill' in event:
        print("Performing backfill run...")
        start_time = int(datetime.fromisoformat(
            event['backfill']['startTime']).timestamp())
        end_time = int(datetime.fromisoformat(
            event['backfill']['endTime']).timestamp())

    for account_id in SOURCE_ACCOUNT_IDS:
        print(f"--- Processing Account: {account_id} ---")
        try:
            role_arn = SOURCE_ROLE_TO_ASSUME_ARN_TEMPLATE.replace(
                '${SourceAccountId}', account_id)
            assumed_role = sts_client.assume_role(
                RoleArn=role_arn,
                RoleSessionName="LogIngestionSession"
            )
            credentials = assumed_role['Credentials']

            source_logs_client = boto3.client(
                'logs',
                aws_access_key_id=credentials['AccessKeyId'],
                aws_secret_access_key=credentials['SecretAccessKey'],
                aws_session_token=credentials['SessionToken'],
            )

            for log_group in LOG_GROUP_NAMES.split(','):
                results = run_query(log_group.strip(),
                                    start_time, end_time, source_logs_client)
                write_to_s3(log_group.strip(), results)

        except Exception as e:
            print(
                f"ERROR: Failed to process account {account_id}. Reason: {e}")
            continue

    if 'backfill' not in event:
        update_start_time(end_time)

    return {'statusCode': 200, 'body': json.dumps('Log ingestion complete.')}
