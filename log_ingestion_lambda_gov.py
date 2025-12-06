import os
import json
import boto3
import time
import gzip
from datetime import datetime, timedelta, timezone

ssm_client = boto3.client('ssm')
logs_client = boto3.client('logs')
s3_client = boto3.client('s3')
sts_client = boto3.client('sts')

# --- Environment Variables ---
# The ARN of the role to assume in source accounts
SOURCE_ROLE_TO_ASSUME_ARN_TEMPLATE = os.environ['SOURCE_ROLE_TO_ASSUME_ARN_TEMPLATE']
# The name of the central S3 bucket
DESTINATION_BUCKET = os.environ['DESTINATION_BUCKET']
# The name of the SSM Parameter for state management
STATE_SSM_PARAMETER_NAME = os.environ['STATE_SSM_PARAMETER_NAME']
# Comma-separated list of log groups to query
LOG_GROUP_NAMES = os.environ['LOG_GROUP_NAMES']
# Comma-separated list of source account IDs
SOURCE_ACCOUNT_IDS = os.environ['SOURCE_ACCOUNT_IDS'].split(',')
# The query to execute
LOG_QUERY = os.environ['LOG_QUERY']
# The schedule interval in minutes, used to calculate default start time
SCHEDULE_INTERVAL_MINUTES = int(
    os.environ.get('SCHEDULE_INTERVAL_MINUTES', '60'))


def get_start_time():
    """
    Retrieves the start time for the query from the SSM Parameter Store.
    If the parameter doesn't exist, it defaults to the schedule interval.
    """
    try:
        parameter = ssm_client.get_parameter(Name=STATE_SSM_PARAMETER_NAME)
        return int(parameter['Parameter']['Value'])
    except ssm_client.exceptions.ParameterNotFound:
        print(
            f"SSM Parameter '{STATE_SSM_PARAMETER_NAME}' not found. Defaulting to last {SCHEDULE_INTERVAL_MINUTES} minutes.")
        return int((datetime.now(timezone.utc) - timedelta(minutes=SCHEDULE_INTERVAL_MINUTES)).timestamp())


def update_start_time(timestamp):
    """Updates the SSM Parameter with the new timestamp for the next run."""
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

    # Poll for query completion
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

    # Use the current time for partitioning
    now = datetime.now(timezone.utc)
    year = now.strftime('%Y')
    month = now.strftime('%m')
    day = now.strftime('%d')
    hour = now.strftime('%H')

    # Sanitize log group name for S3 path
    s3_log_group_name = log_group_name.strip('/').replace('/', '-')

    s3_key = (
        f"govcloud/loggroup_name={s3_log_group_name}/year={year}/month={month}/day={day}/hour={hour}/"
        f"{now.strftime('%M-%S')}-{int(now.timestamp())}.json.gz"
    )

    # Format results as newline-delimited JSON and compress
    log_data = "\n".join([json.dumps(res) for res in results])
    compressed_log_data = gzip.compress(log_data.encode('utf-8'))

    print(
        f"Writing {len(results)} records to s3://{DESTINATION_BUCKET}/{s3_key}")
    s3_client.put_object(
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

    # Allow for manual invocation to backfill data
    if 'backfill' in event:
        print("Performing backfill run...")
        start_time = int(datetime.fromisoformat(
            event['backfill']['startTime']).timestamp())
        end_time = int(datetime.fromisoformat(
            event['backfill']['endTime']).timestamp())

    for account_id in SOURCE_ACCOUNT_IDS:
        print(f"--- Processing Account: {account_id} ---")
        try:
            # Assume role in the source account
            role_arn = SOURCE_ROLE_TO_ASSUME_ARN_TEMPLATE.replace(
                '${SourceAccountId}', account_id)
            assumed_role = sts_client.assume_role(
                RoleArn=role_arn,
                RoleSessionName="LogIngestionSession"
            )
            credentials = assumed_role['Credentials']

            # Create a logs client with the assumed role credentials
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
            # Continue to the next account even if one fails
            continue

    # Only update the state if it was not a backfill run
    if 'backfill' not in event:
        update_start_time(end_time)

    return {'statusCode': 200, 'body': json.dumps('Log ingestion complete.')}
