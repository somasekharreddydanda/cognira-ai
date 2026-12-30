# 1. Encryption and Tokenization Controls
PCI SSC mandates PCI-DSS v4.0 controls to protect cardholder primary account numbers (PAN). Stored card data must use AES-256 encryption with tokenization; data in transit requires TLS 1.3. Owner: Payment Security.

# 2. Access Control and Audit
MFA and RBAC strictly mitigate unauthorized access. Key rotation runs every 365 days with quarterly audit evidence logs retained for 3 years. Breach notification under GDPR requires reporting within 72 hours.