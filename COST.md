# Understanding the Cost of the Cross-Partition Logging Solution

This document breaks down how each AWS service in this solution generates costs. Understanding these cost drivers is essential for managing the operational expenses of the log ingestion pipeline.

---

## Service Cost Breakdown

### 1. AWS CloudWatch Logs

CloudWatch Logs has two primary cost components:

-   **Ingestion**: You are charged per GB of log data ingested into CloudWatch.
    -   **In Our Solution**: This is a primary cost driver. However, we mitigate this by using a specific filter pattern (`?ERROR ?error...`) at the source. This ensures that only relevant error logs are sent from the source applications, significantly reducing the volume of ingested data compared to sending all logs.
-   **Storage**: You are charged per GB-month for any logs you choose to store in CloudWatch Logs.
    -   **In Our Solution**: This cost is minimal. We are not archiving logs within CloudWatch itself; instead, we are immediately streaming them to Kinesis Firehose. Therefore, we only incur storage costs for the short duration logs are held before streaming.

### 2. AWS Kinesis Data Firehose

Firehose pricing is straightforward and based on the volume of data you process.

-   **Ingestion Volume**: The primary cost is per GB of data ingested into the Firehose delivery stream.
    -   **In Our Solution**: We have two Firehose streams (one in GovCloud, one in the public region). The cost is directly proportional to the volume of error logs that pass through the CloudWatch filter. By enabling GZIP compression on the Firehose streams, we reduce the amount of data written to S3, which lowers downstream storage costs.

### 3. AWS S3 (Simple Storage Service)

S3 costs are driven by storage volume, storage class, and the number of requests.

-   **Storage**: You are charged per GB-month based on the storage class used.
    -   **In Our Solution**: This is a significant long-term cost driver. We manage this by:
        1.  **Compression**: Firehose compresses the data using GZIP, reducing the storage footprint in S3.
        2.  **Lifecycle Policy**: We automatically transition logs from the S3 Standard class to the more cost-effective S3 Glacier storage class after 180 days (6 months), significantly reducing long-term archival costs.
-   **Requests & Data Transfer**: You are charged for actions like `PUT`, `GET`, `LIST`, and for data transferred out of an S3 region.
    -   **In Our Solution**: The Lambda function in the public partition makes `PUT` requests to the S3 bucket in the GovCloud partition. While there are costs associated with cross-region data transfer, the overall data volume is minimized due to source filtering.

### 4. AWS Lambda

Lambda pricing is based on the number of times the function is invoked and its execution duration.

-   **Requests**: You are charged a small amount for every million requests.
    -   **In Our Solution**: The `LogForwarderFunction` is invoked by Kinesis Firehose. We have optimized this by increasing the Firehose buffer interval to 300 seconds (5 minutes) and the buffer size to 5MB. This batches more log data into a single payload, drastically reducing the total number of Lambda invocations needed to process the same volume of logs.
-   **Duration (GB-seconds)**: You are charged for the total compute time your function uses, measured in GB-seconds.
    -   **In Our Solution**: The forwarder function is lightweight. Its execution time is very short, as it primarily retrieves a secret and forwards data. This component of the cost is expected to be low.

### 5. AWS Secrets Manager

Secrets Manager costs are predictable and generally low for this architecture.

-   **Per Secret**: You are charged a monthly fee for each secret stored.
    -   **In Our Solution**: We store only one secret, so this is a small, fixed monthly cost.
-   **API Calls**: You are charged per 10,000 API calls.
    -   **In Our Solution**: The Lambda function only calls `GetSecretValue` when it experiences a cold start. Because the function's environment and clients are reused for subsequent invocations, the number of API calls is very low, and this cost is typically negligible.

---

## Summary of Implemented Cost Optimizations

1.  **Log Filtering at Source**: Prevents non-error logs from ever entering the pipeline, providing the largest cost savings.
2.  **Firehose Compression**: Reduces S3 storage costs by storing smaller, GZIP-compressed log files.
3.  **Firehose Buffering**: Reduces Lambda costs by decreasing the number of invocations.
4.  **S3 Lifecycle Management**: Reduces long-term storage costs by moving older logs to Glacier.
