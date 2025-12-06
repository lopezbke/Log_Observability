# Cross-Partition Error Log Ingestion

This project provides a set of CloudFormation templates to create a secure, multi-partition log ingestion pipeline. The pipeline captures error logs from source accounts in both public and GovCloud partitions and delivers them to a central S3 bucket in a GovCloud logging account.

## Architecture

The solution uses a scheduled, "pull"-based architecture with Amazon EventBridge, AWS Lambda, CloudWatch Logs Insights, and IAM to achieve cross-partition log shipping. This model avoids real-time streaming services in favor of periodic batch ingestion, which simplifies the architecture and reduces cost.

- **Intra-Partition (GovCloud)**: An EventBridge rule in the central GovCloud account triggers a Lambda function on a schedule. This function queries error logs from the GovCloud source accounts for a specific time window and writes them directly to the central S3 bucket.
- **Cross-Partition (Public to GovCloud)**: A similar EventBridge rule in a "forwarding" public account triggers a Lambda function. This function queries error logs from public source accounts. It then retrieves credentials for a cross-partition IAM user from AWS Secrets Manager and uses them to write the logs to the central S3 bucket in GovCloud.
- **State Management**: To avoid ingesting duplicate logs, the Lambda functions use AWS Systems Manager (SSM) Parameter Store to save the timestamp of the last log processed. On the next run, the function queries for logs created after that timestamp.
- **Central GovCloud Account**: Hosts the central S3 bucket, the intra-partition ingestion Lambda, and the IAM user that grants write access to the public partition's Lambda function.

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

## Build and Deployment using AWS SAM

This project is structured as an AWS Serverless Application Model (SAM) project. The SAM CLI simplifies the build and deployment process by automatically packaging the Lambda code, uploading it to S3, and deploying the CloudFormation stacks.

### Prerequisites

- Install the [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/serverless-sam-cli-install.html).
- Configure AWS CLI profiles for each of your accounts (e.g., `gov-central-account`, `public-forwarding-account`, etc.).

### Build Step

The `sam build` command compiles your application and places the build artifacts in the `.aws-sam` directory. Run this command from the root of the project.

```bash
sam build
```

## Deployment Order

The CloudFormation templates must be deployed in the following order:

1.  **`central-account-gov.yaml`**:
    -   **Account**: GovCloud Central Account (`govCloud.centralAccountId`)
    -   **Action**: Create Stack
    -   **Parameters**:
        -   `PublicForwardingAccountId`: The ID of the public forwarding account (`publicCloud.forwardingAccountId`).
        -   `GovCloudSourceAccountIds`: A comma-separated string of all GovCloud source account IDs.
        -   `LogGroupNames`: A comma-separated list of log groups to query.

2.  **`forwarding-account-public.yaml`**:
    -   **Account**: Public Forwarding Account (`publicCloud.forwardingAccountId`)
    -   **Action**: Create Stack
    -   **Parameters**:
        -   `PublicSourceAccountIds`: A comma-separated string of all public source account IDs (`publicCloud.sourceAccountIds`).
        -   `GovCloudCentralAccountId`: The ID of the GovCloud central account (`govCloud.centralAccountId`).
        -   `GovCloudRegion`: The region of the GovCloud central account.
        -   `LogGroupNames`: A comma-separated list of log groups to query.

3.  **`source-account-gov.yaml`**:
    -   **Account**: Each GovCloud Source Account (`govCloud.sourceAccountIds`)
    -   **Action**: Create Stack
    -   **Parameters**:
        -   `GovCloudCentralAccountId`: The ID of the GovCloud central account (`govCloud.centralAccountId`).

4.  **`source-account-public.yaml`**:
    -   **Account**: Each Public Source Account (`publicCloud.sourceAccountIds`)
    -   **Action**: Create Stack
    -   **Parameters**:
        -   `PublicForwardingAccountId`: The ID of the public forwarding account (`publicCloud.forwardingAccountId`).

## Example Deployment Script Logic

A deployment script would parse the `config.yaml` file and use the `sam deploy` command. This command handles uploading the code and creating/updating the CloudFormation stack in one step.

```bash
# Assumes you have run 'sam build' and configured AWS CLI profiles.

# 1. Deploy central-account-gov.yaml
sam deploy \
  --template-file .aws-sam/build/central-account-gov.yaml \
  --stack-name CentralLoggingInfrastructure \
  --s3-bucket <your-gov-deployment-bucket> \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    PublicForwardingAccountId=<...> \
    GovCloudSourceAccountIds=<...> \
  --profile gov-central-account

# 2. Deploy forwarding-account-public.yaml
sam deploy \
  --template-file .aws-sam/build/forwarding-account-public.yaml \
  --stack-name PublicForwardingInfrastructure \
  --s3-bucket <your-public-deployment-bucket> \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    PublicSourceAccountIds=<...> \
    GovCloudCentralAccountId=<...> \
    GovCloudRegion=<...> \
  --profile public-forwarding-account

# 3. Deploy source account roles using standard CloudFormation
aws cloudformation create-stack \
  --stack-name CentralLogQueryRole \
  --template-body file://source-account-gov.yaml \
  --parameters ParameterKey=GovCloudCentralAccountId,ParameterValue=<...> \
  --profile gov-source-account-1
```