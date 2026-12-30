# 1. Message Mapping Table
SWIFT cross-border payments migrate legacy MT formats to structured ISO 20022 MX messages to improve AML screening precision and straight-through processing.

| Legacy MT | ISO 20022 MX | Business Purpose | STP Target |
| --- | --- | --- | --- |
| MT103 | pacs.008 | Customer Credit Transfer | 98.5% |
| MT202 | pacs.009 | Bank-to-Bank Transfer | 99.2% |
| MT940 | camt.053 | End-of-Day Statement | 99.6% |

# 2. Compliance Integration
Structured debtor and creditor address elements reduce false-positive sanctions hits by enabling deterministic KYC verification.