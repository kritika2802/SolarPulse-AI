#!/usr/bin/env bash
# Register the SolarPulse MCP API in Microsoft Entra ID. NOT executed by the project.
# Requires permission to create app registrations in your tenant. No secrets are created:
# the server only VALIDATES tokens; clients obtain them with their own identity.
set -euo pipefail

API_NAME="${API_NAME:-solarpulse-mcp-api}"
API_URI="${API_URI:-api://solarpulse-mcp}"
AZURE_CLI_CLIENT_ID="04b07795-8ddb-461a-bbee-02f9e1bf7b46"   # Azure CLI public client (verify in your tenant)

# 1) App registration with two app roles and v2 access tokens.
APP_ID=$(az ad app create --display-name "$API_NAME" --identifier-uris "$API_URI" \
  --sign-in-audience AzureADMyOrg --app-roles @"$(dirname "$0")/app-roles.json" \
  --requested-access-token-version 2 --query appId -o tsv)
OBJ_ID=$(az ad app show --id "$APP_ID" --query id -o tsv)

# 2) A delegated scope, pre-authorized for the Azure CLI so a developer can run:
#    az account get-access-token --scope "$API_URI/.default"
SCOPE_ID=$(python3 -c "import uuid; print(uuid.uuid4())")
az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$OBJ_ID" \
  --headers "Content-Type=application/json" --body "{
    \"api\": {
      \"oauth2PermissionScopes\": [{
        \"id\": \"$SCOPE_ID\", \"value\": \"user_impersonation\", \"type\": \"User\", \"isEnabled\": true,
        \"adminConsentDisplayName\": \"Access SolarPulse MCP\",
        \"adminConsentDescription\": \"Call the SolarPulse MCP server as the signed-in user.\"
      }]
    }
  }"
az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$OBJ_ID" \
  --headers "Content-Type=application/json" --body "{
    \"api\": { \"preAuthorizedApplications\": [{
      \"appId\": \"$AZURE_CLI_CLIENT_ID\", \"delegatedPermissionIds\": [\"$SCOPE_ID\"] }] }
  }"

# 3) Service principal (enterprise app) so roles can be assigned.
SP_ID=$(az ad sp create --id "$APP_ID" --query id -o tsv)

# 4) Assign yourself the Reader role (repeat with SolarPulse.Operate for operators).
ME=$(az ad signed-in-user show --query id -o tsv)
READ_ROLE_ID=$(az ad app show --id "$APP_ID" --query "appRoles[?value=='SolarPulse.Read'].id" -o tsv)
az rest --method POST --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$SP_ID/appRoleAssignedTo" \
  --headers "Content-Type=application/json" \
  --body "{\"principalId\":\"$ME\",\"resourceId\":\"$SP_ID\",\"appRoleId\":\"$READ_ROLE_ID\"}"

echo "API application id: $APP_ID"
echo "Audience (SOLARPULSE_ENTRA_AUDIENCE / Bicep entraAudience): $API_URI"
