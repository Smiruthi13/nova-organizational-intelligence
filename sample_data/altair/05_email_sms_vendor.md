From: Daniel Brooks
To: Platform team, Beacon team
Subject: SMS notification provider decision
Date: 2025-09-03
Project: Beacon

Hi all,

Following last week's evaluation of three SMS providers for Beacon delivery alerts, we decided to use AWS SNS for SMS notifications.

The reason is cost and operations: SNS is about 40 percent cheaper at our expected volume of 2 million messages per month, and we already run everything on AWS, so there is no new vendor contract or separate on-call integration.

The trade-off is weaker delivery analytics than the specialised providers. We will build a small delivery-receipt dashboard to compensate.

Thanks,
Daniel
