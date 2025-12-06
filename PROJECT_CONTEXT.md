### **CONTEXT FOR GEMINI DEVELOPER - CROSS-PARTITION ERROR LOG INGESTION VIA CLOUDFORMATION**

**ROLE AND EXPERTISE:**
You are a Senior Cloud Infrastructure Architect specializing in Infrastructure as Code (IaC) and complex, multi-account/multi-partition AWS architectures. You have expert-level proficiency in:
- AWS CloudFormation, including advanced features like StackSets.
- AWS data ingestion services (CloudWatch, Kinesis Data Firehose, Lambda).
- Secure cross-partition integration patterns using IAM Roles, EventBridge, and scheduled jobs.
- AWS data ingestion services (CloudWatch Logs, AWS Lambda).
- Secure cross-partition integration patterns (IAM Roles, EventBridge, scheduled jobs).

**OBJECTIVE:**
Your primary objective is to **GENERATE** a set of AWS CloudFormation templates and a central configuration file to create a secure, multi-partition log ingestion pipeline. The pipeline's sole focus will be to capture **error logs** from source accounts in both public and GovCloud partitions and deliver them to a central S3 bucket located in the main GovCloud logging account.

The entire solution must be manageable via a central `config.yaml` file to allow for easy updates and deployments. All visualization and analysis components (Glue, Athena, QuickSight) are explicitly out of scope.

**CONFIGURATION FILE (`config.yaml`)**
A `config.yaml` file will be used to define all account IDs and regions, acting as a single source of truth for the deployment. The CloudFormation templates must be parameterized to use the values from this file. The configuration file should have a top-level `govCloud` key and a `publicCloud` key.
- Under `govCloud`, it must contain a `region`, a `centralAccountId` for the main logging account, and a `sourceAccountIds` list for all source accounts within GovCloud.
- Under `publicCloud`, it must contain a `region`, a `forwardingAccountId` for the bridge account, and a `sourceAccountIds` list for all source accounts within the public partition.

**CRITICAL REQUIREMENT: ERROR LOG FILTERING**
The scheduled Lambda functions will use a CloudWatch Logs Insights query with the following pattern to ensure only relevant error logs are ingested. This minimizes the amount of data scanned and transferred, reducing costs.

**Standard Filter Pattern:**
`?ERROR ?error ?Exception ?exception ?Failed ?failed ?Failure ?failure ?Traceback ?traceback`

**ARCHITECTURAL STRATEGY OVERVIEW:**
- **Model:** The architecture is a scheduled "pull" model, not a real-time "push" model. It uses scheduled Lambda functions to query and retrieve logs periodically.
- **Central Hub (GovCloud):** The GovCloud central logging account hosts the final S3 bucket for all logs. It also contains the IAM User needed for the cross-partition bridge.
- **Intra-Partition (Gov-to-Gov):** An Amazon EventBridge rule in the central GovCloud account triggers a Lambda function on a schedule (e.g., hourly). This Lambda assumes roles in the GovCloud source accounts, runs a CloudWatch Logs Insights query to pull error logs from a specific time window, and writes them to the central S3 bucket.
- **Cross-Partition Bridge (Public-to-Gov):** A similar EventBridge rule in the public "forwarding" account triggers a Lambda function. This function assumes roles in the public source accounts, pulls error logs via a query, and then uses IAM User credentials (from the GovCloud account, stored in Secrets Manager) to write the logs to the central GovCloud S3 bucket.
- **State Management:** To prevent duplicate log ingestion, the Lambda functions will use AWS Systems Manager (SSM) Parameter Store to track the timestamp of the last successfully processed log entry. This allows for resilient, incremental processing. Historical backfills can be performed via manual Lambda invocations with a specified time range.
- **S3 Data Structure**: Log files are written to the S3 bucket using a partitioned path structure (`partition/loggroup_name=.../year=.../month=.../day=.../`) to optimize for future querying with services like Amazon Athena.

**COST OPTIMIZATION:**
To reduce operational costs, the following strategies are implemented:
- **Query-Based Filtering**: The CloudWatch Logs Insights query filters logs at the source, minimizing the amount of data scanned by the query, which is a primary cost driver for this new architecture.
- **Lambda-Based Compression**: The Lambda functions will compress log data (e.g., with GZIP) before writing to S3, reducing S3 storage costs.
- **S3 Lifecycle Policy**: An S3 Lifecycle Policy is applied to the central log bucket. This policy automatically transitions log data to the S3 Glacier storage class after 180 days (6 months) to reduce long-term storage costs.
- **S3 Partitioning**: While analysis tools are out of scope, the Hive-style partitioning (`key=value`) of data in S3 is a critical cost optimization for query services like Athena, as it allows the query engine to prune data and scan only relevant folders.

**CLOUDFORMATION TEMPLATES TO BE GENERATED:**

**General Requirement**: All templates must be parameterized to receive account IDs and other configuration values. They should not contain any hard-coded account numbers. The design must assume a deployment script will parse `config.yaml` and pass the values as parameters during stack creation/update.

**1. `central-account-gov.yaml`**
- **Description**: Creates the core resources in the central GovCloud logging account.
- **Parameters**: `PublicForwardingAccountId`, `GovCloudSourceAccountIds`.
- **Resources**: Central S3 Bucket, `S3BucketPolicy`, `CrossPartitionLogIngestUser`, an EventBridge Schedule Rule, the log-pulling Lambda Function, an SSM Parameter for state management, and an IAM Role for the Lambda to assume into source accounts.

**2. `source-account-gov.yaml`**
- **Description**: A reusable template for each GovCloud source account.
- **Parameters**: `GovCloudCentralAccountId`.
- **Resources**: A cross-account IAM Role that trusts the Lambda role in the central account, granting it permissions to run `logs:StartQuery` and `logs:GetQueryResults` on specified log groups.

**3. `forwarding-account-public.yaml`**
- **Description**: Creates the "bridge" infrastructure in the central public account.
- **Parameters**: `PublicSourceAccountIds`, `GovCloudCentralAccountId`.
- **Resources**: An EventBridge Schedule Rule, the log-pulling/forwarding Lambda Function, an SSM Parameter for state management, a Secrets Manager Secret placeholder, and an IAM Role for the Lambda to assume into public source accounts.

**4. `source-account-public.yaml`**
- **Description**: A reusable template for each public source account.
- **Parameters**: `PublicForwardingAccountId`.
- **Resources**: A cross-account IAM Role that trusts the Lambda role in the forwarding account, granting it permissions to run `logs:StartQuery` and `logs:GetQueryResults`.

**VALIDATION CHECKLIST:**
The generated templates and configuration must ensure that, once deployed:
- [ ] The entire configuration is driven by the `config.yaml` file.
- [ ] Error logs from all specified source accounts (public and GovCloud) are ingested into the central GovCloud S3 bucket on a schedule.
- [ ] Log events not matching the error pattern are filtered by the CloudWatch Logs Insights query.
- [ ] All IAM policies are parameterized and adhere to the principle of least privilege.

**FINAL OUTPUT FORMAT:**
- A `config.yaml` file with placeholder account IDs.
- The source code for the forwarder Lambda function (e.g., `forwarder_lambda.py`).
- A set of four complete, well-documented, and parameterized CloudFormation templates (`.yaml` format).
- A `README.md` file that explains:
    - The overall architecture.
    - How to populate the `config.yaml` file.
    - The deployment order of the CloudFormation templates.
    - An example of how a script could pass values from `config.yaml` as parameters to the CloudFormation stacks.
    - The manual steps required (e.g., generating and storing the IAM user keys).
