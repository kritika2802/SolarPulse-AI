// SolarPulse AI - Stage D: remote MCP server on Azure Container Apps (Milestone 7).
// NOT deployed. Compiled with Bicep 0.48.1 (`bicep build`); review docs/remote-deployment.md
// and the cost notes before running `az deployment group create`.
targetScope = 'resourceGroup'

@description('Azure region.')
param location string = resourceGroup().location

@description('Short prefix for resource names (lowercase letters/digits).')
@minLength(3)
@maxLength(12)
param namePrefix string = 'solarpulse'

@description('Container image, e.g. ghcr.io/<owner>/solarpulse-mcp:<git-sha>. Use an immutable tag.')
param containerImage string

@description('Microsoft Entra tenant that issues access tokens for the MCP API.')
param entraTenantId string = tenant().tenantId

@description('Audience (application ID URI) of the SolarPulse API app registration, e.g. api://solarpulse-mcp.')
param entraAudience string

@description('Existing ADLS Gen2 account from Stage B (same resource group).')
param storageAccountName string

@description('ADLS file system (container) holding SolarPulse data.')
param storageFileSystem string = 'solarpulse'

@description('Folder prefix inside the file system.')
param adlsPrefix string = 'dev'

@description('Dataset served by the MCP server.')
param datasetId string = 'solar_power_generation'

@minValue(0)
@maxValue(1)
@description('0 = scale to zero when idle (cheapest, cold start on first request).')
param minReplicas int = 0

@minValue(1)
@maxValue(5)
param maxReplicas int = 2

@minValue(1)
@maxValue(6000)
param rateLimitPerMinute int = 60

@description('Daily Log Analytics ingestion cap in GB (cost guard-rail).')
param logDailyQuotaGb string = '0.5'

@description('Built-in role: Storage Blob Data Reader. Verify: az role definition list --name "Storage Blob Data Reader" --query [].name')
param storageBlobDataReaderRoleId string = '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'

@description('Built-in role: Monitoring Metrics Publisher (Entra-authenticated telemetry ingestion). Verify as above.')
param monitoringMetricsPublisherRoleId string = '3913510d-42f4-4e42-8a64-420c390055eb'

var tags = {
  project: 'solarpulse'
  component: 'mcp-server'
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${namePrefix}-logs'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: json(logDailyQuotaGb) }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${namePrefix}-appi'
  location: location
  kind: 'web'
  tags: tags
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
    DisableLocalAuth: true // ingestion only with Entra (managed identity)
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${namePrefix}-mcp-id'
  location: location
  tags: tags
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' existing = {
  parent: storage
  name: 'default'
}

resource fileSystem 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' existing = {
  parent: blobService
  name: storageFileSystem
}

// Least privilege: read-only, scoped to the single container.
resource storageReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(fileSystem.id, identity.id, storageBlobDataReaderRoleId)
  scope: fileSystem
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataReaderRoleId)
  }
}

resource telemetryPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(appInsights.id, identity.id, monitoringMetricsPublisherRoleId)
  scope: appInsights
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
  }
}

resource containerEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${namePrefix}-env'
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${namePrefix}-mcp'
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  dependsOn: [storageReader, telemetryPublisher]
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'http'
        allowInsecure: false // HTTPS only at the ingress
      }
      secrets: [
        {
          // Not a credential when local auth is disabled, but kept out of plain env vars.
          name: 'appinsights-connection-string'
          value: appInsights.properties.ConnectionString
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'mcp'
          image: containerImage
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: [
            { name: 'SOLARPULSE_HTTP_HOST', value: '0.0.0.0' }
            { name: 'SOLARPULSE_HTTP_PORT', value: '8000' }
            { name: 'SOLARPULSE_HTTP_AUTH_MODE', value: 'entra' }
            { name: 'SOLARPULSE_ENTRA_TENANT_ID', value: entraTenantId }
            { name: 'SOLARPULSE_ENTRA_AUDIENCE', value: entraAudience }
            { name: 'SOLARPULSE_PUBLIC_BASE_URL', value: 'https://${namePrefix}-mcp.${containerEnv.properties.defaultDomain}' }
            { name: 'SOLARPULSE_HTTP_ALLOWED_HOSTS', value: '["${namePrefix}-mcp.${containerEnv.properties.defaultDomain}"]' }
            { name: 'SOLARPULSE_RATE_LIMIT_PER_MINUTE', value: string(rateLimitPerMinute) }
            { name: 'SOLARPULSE_STORAGE_BACKEND', value: 'adls' }
            { name: 'SOLARPULSE_ADLS_ACCOUNT_URL', value: 'https://${storageAccountName}.dfs.${environment().suffixes.storage}' }
            { name: 'SOLARPULSE_ADLS_FILE_SYSTEM', value: storageFileSystem }
            { name: 'SOLARPULSE_ADLS_PREFIX', value: adlsPrefix }
            { name: 'SOLARPULSE_DATASET_ID', value: datasetId }
            { name: 'SOLARPULSE_CACHE_DIR', value: '/tmp/solarpulse-cache' }
            { name: 'SOLARPULSE_LOG_LEVEL', value: 'INFO' }
            { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId } // DefaultAzureCredential -> this identity
            { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', secretRef: 'appinsights-connection-string' }
            { name: 'SOLARPULSE_APPINSIGHTS_USE_MANAGED_IDENTITY', value: 'true' }
          ]
          probes: [
            {
              type: 'Liveness'
              httpGet: { path: '/healthz', port: 8000 }
              initialDelaySeconds: 10
              periodSeconds: 30
            }
            {
              type: 'Readiness'
              httpGet: { path: '/healthz', port: 8000 }
              periodSeconds: 10
            }
          ]
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
        rules: [
          {
            name: 'http-concurrency'
            http: { metadata: { concurrentRequests: '20' } }
          }
        ]
      }
    }
  }
}

output mcpUrl string = 'https://${app.properties.configuration.ingress.fqdn}/mcp'
output healthUrl string = 'https://${app.properties.configuration.ingress.fqdn}/healthz'
output managedIdentityClientId string = identity.properties.clientId
output appInsightsName string = appInsights.name
