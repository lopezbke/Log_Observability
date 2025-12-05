# Cross-Partition Error Log Ingestion

This project provides a set of CloudFormation templates to create a secure, multi-partition log ingestion pipeline. The pipeline captures error logs from source accounts in both public and GovCloud partitions and delivers them to a central S3 bucket in a GovCloud logging account.

## Architecture

The solution uses a combination of CloudWatch Logs, Kinesis Data Firehose, Lambda, and IAM to achieve cross-partition log shipping.

- **GovCloud Source Accounts**: Use a CloudWatch Logs Subscription Filter to send error logs directly to a Kinesis Firehose in the central GovCloud account.
- **Public Source Accounts**: Use a CloudWatch Logs Subscription Filter to send error logs to a Kinesis Firehose in a "forwarding" public account.
- **Public Forwarding Account**: This Firehose is configured to trigger a Lambda function. The Lambda function assumes an IAM role to retrieve credentials for a cross-partition IAM user. These credentials are used to write the logs to the central S3 bucket in GovCloud.
- **GovCloud Central Account**: Hosts the central S3 bucket, a Kinesis Firehose for GovCloud logs, and the IAM user that grants write access to the public partition's Lambda function.

## Configuration

All configuration is managed via the `config.yaml` file. You must populate this file with your account IDs and desired regions before deployment.

```yaml
govCloud:
  region: "us-gov-west-1"
  centralAccountId: "111111111111"
  sourceAccountIds:
    - "222222222222"
    - "333333333333"

publicCloud:
  region: "us-east-1"
  forwardingAccountId: "444444444444"
  sourceAccountIds:
    - "555555555555"
    - "666666666666"
```

## Manual Prerequisites

Before deploying the CloudFormation stacks, you must perform one manual step:

1.  **Create IAM User Access Keys**: After the `central-account-gov.yaml` stack is deployed in the GovCloud central account, it will create an IAM User named `CrossPartitionLogIngestUser`.
2.  **Generate Access Key**: Manually generate an access key and secret key for this user in the AWS console.
3.  **Store in Secrets Manager**: In the **public forwarding account**, create a secret in AWS Secrets Manager.
    -   **Secret Name**: `CrossPartitionLogIngestUser/accesskey`
    -   **Secret Value**: Store the access key and secret key as a JSON object:
        ```json
        {
          "AccessKeyId": "AKIA...",
          "SecretAccessKey": "..."
        }
        ```

This secret provides the Lambda function in the public partition with the necessary permissions to write to the S3 bucket in the GovCloud partition.

## Deployment Order

The CloudFormation templates must be deployed in the following order:

1.  **`central-account-gov.yaml`**:
    -   **Account**: GovCloud Central Account (`govCloud.centralAccountId`)
    -   **Action**: Create Stack
    -   **Parameters**:
        -   `PublicForwardingAccountId`: The ID of the public forwarding account (`publicCloud.forwardingAccountId`).

2.  **`forwarding-account-public.yaml`**:
    -   **Account**: Public Forwarding Account (`publicCloud.forwardingAccountId`)
    -   **Action**: Create Stack
    -   **Parameters**:
        -   `PublicSourceAccountIds`: A comma-separated string of all public source account IDs (`publicCloud.sourceAccountIds`).

3.  **`source-account-gov.yaml`**:
    -   **Account**: Each GovCloud Source Account (`govCloud.sourceAccountIds`)
    -   **Action**: Create Stack (one stack per log group you want to monitor)
    -   **Parameters**:
        -   `LogGroupName`: The name of the CloudWatch Log Group.
        -   `GovCloudCentralAccountId`: The ID of the GovCloud central account (`govCloud.centralAccountId`).
        -   `GovCloudFirehoseArn`: The ARN of the Firehose from the output of the `central-account-gov.yaml` stack.

4.  **`source-account-public.yaml`**:
    -   **Account**: Each Public Source Account (`publicCloud.sourceAccountIds`)
    -   **Action**: Create Stack (one stack per log group you want to monitor)
    -   **Parameters**:
        -   `LogGroupName`: The name of the CloudWatch Log Group.
        -   `PublicForwardingAccountId`: The ID of the public forwarding account (`publicCloud.forwardingAccountId`).
        -   `PublicFirehoseArn`: The ARN of the Firehose from the output of the `forwarding-account-public.yaml` stack.

## Example Deployment Script Logic

A deployment script would parse the `config.yaml` file and use the AWS CLI to create the stacks. Here is a conceptual example of how you might pass parameters.

```bash
# Assumes you have configured AWS CLI profiles for each account

# 1. Deploy central-account-gov.yaml
aws cloudformation create-stack \
  --stack-name CentralLoggingInfrastructure \
  --template-body file://central-account-gov.yaml \
  --parameters ParameterKey=PublicForwardingAccountId,ParameterValue=<public_forwarding_account_id> \
  --profile gov-central-account

# (Wait for stack completion and get Firehose ARN output)

# 2. Deploy source-account-gov.yaml for each source and log group
aws cloudformation create-stack \
  --stack-name MyGovApp-LogErrorSubscription \
  --template-body file://source-account-gov.yaml \
  --parameters \
      ParameterKey=LogGroupName,ParameterValue=/my/gov/app/log/group \
      ParameterKey=GovCloudCentralAccountId,ParameterValue=<gov_central_account_id> \
      ParameterKey=GovCloudFirehoseArn,ParameterValue=<gov_firehose_arn> \
  --profile gov-source-account-1
```