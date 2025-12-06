# Understanding the Cost of the Cross-Partition Logging Solution

This document breaks down how each AWS service in this solution generates costs. Understanding these cost drivers is essential for managing the operational expenses of the log ingestion pipeline.

---

## Service Cost Breakdown

### 1. AWS CloudWatch Logs

CloudWatch Logs has two primary cost components:
-   **Ingestion & Storage**: These are standard costs for any application logging to CloudWatch. Our solution does not alter these initial costs.
-   **Logs Insights Queries**: You are charged based on the amount of data scanned by the queries run by the Lambda function.
    -   **In Our Solution**: This is a new, primary cost driver. We mitigate this by:
        1.  **Narrow Time Ranges**: The scheduled Lambda queries a small, recent time window (e.g., the last hour), which limits the amount of data scanned per run.
        2.  **Targeted Log Groups**: Queries are run only against specified log groups, not all logs in an account.

### 2. AWS S3 (Simple Storage Service)

S3 costs are driven by storage volume, storage class, and the number of requests.

-   **Storage**: You are charged per GB-month based on the storage class used.
    -   **In Our Solution**: This is a significant long-term cost driver. We manage this by:
        1.  **Compression**: The Lambda function compresses the data using GZIP before writing to S3, reducing the storage footprint.
        2.  **Lifecycle Policy**: We automatically transition logs from the S3 Standard class to the more cost-effective S3 Glacier storage class after 180 days (6 months), significantly reducing long-term archival costs.
-   **Requests & Data Transfer**: You are charged for actions like `PUT`, `GET`, `LIST`, and for data transferred out of an S3 region.
    -   **In Our Solution**: The Lambda function in the public partition makes `PUT` requests to the S3 bucket in the GovCloud partition. While there are costs associated with cross-region data transfer, the overall data volume is minimized due to source filtering. The partitioned data structure also enables more efficient `LIST` operations for any downstream processing.

### 4. AWS Lambda

Lambda pricing is based on the number of times the function is invoked and its execution duration.
-   **Requests**: You are charged for each invocation.
    -   **In Our Solution**: The Lambda functions are invoked on a fixed schedule by Amazon EventBridge (e.g., once per hour). This results in a very low and predictable number of requests.
-   **Duration (GB-seconds)**: You are charged for the total compute time your function uses, measured in GB-seconds.
    -   **In Our Solution**: The function's duration will be longer than in the previous architecture, as it needs to initiate a query, poll for completion, retrieve results, and write to S3. The cost will depend on the volume of logs processed in each interval.

### 5. Amazon EventBridge

-   **Events**: You are charged per million events put to the event bus.
    -   **In Our Solution**: We use a scheduled rule, which generates a very small number of events (e.g., 1 per hour per partition). This cost is typically negligible and often falls within the AWS Free Tier.

### 5. AWS Secrets Manager

Secrets Manager costs are predictable and generally low for this architecture.

### 6. AWS Systems Manager (SSM) Parameter Store
-   **Standard Parameters**: Used for storing the last-processed timestamp.
    -   **In Our Solution**: There is no additional charge for standard parameters or for the API interactions (`GetParameter`, `PutParameter`) at this scale. This component has a negligible cost.

-   **Per Secret**: You are charged a monthly fee for each secret stored.
    -   **In Our Solution**: We store only one secret, so this is a small, fixed monthly cost.
-   **API Calls**: You are charged per 10,000 API calls.
    -   **In Our Solution**: The Lambda function only calls `GetSecretValue` when it experiences a cold start. Because the function's environment and clients are reused for subsequent invocations, the number of API calls is very low, and this cost is typically negligible.

---

## Summary of Implemented Cost Optimizations
1.  **Query-Based Filtering**: Minimizes data scanned by CloudWatch Logs Insights, directly reducing query costs.
2.  **Lambda-Based Compression**: Reduces S3 storage costs by storing smaller, GZIP-compressed log files.
3.  **S3 Lifecycle Management**: Reduces long-term storage costs by moving older logs to Glacier.
4.  **Scheduled Invocations**: Creates a predictable, low-frequency invocation pattern for Lambda, minimizing request costs.
5.  **S3 Data Partitioning**: Enables significant cost savings and performance improvements for downstream query services like Amazon Athena by reducing the amount of data scanned per query.
