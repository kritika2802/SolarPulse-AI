# Azure deployment guide

**Nothing in this guide has been executed.** Every command below creates or deletes billable
resources and must be run by you, after you approve the cost. Commands and flags were checked
against `az` 2.91.0 `--help` output on 2026-10-28.

## Stage A — local MVP (done)
No Azure resources. Cost: none.

## Stage B — ADLS Gen2 storage
### Resources
| Resource | Settings | Purpose |
|---|---|---|
| Resource group `rg-solarpulse-dev` | region of your choice (e.g. `norwayeast`) | lifecycle + cleanup boundary |
| Storage account `<unique name>` | StorageV2, Standard_LRS, **hierarchical namespace on**, TLS 1.2, HTTPS only, no public blob access, **Shared Key disabled** | ADLS Gen2 |
| File system (container) `solarpulse` | private | all SolarPulse layers |
| Role assignment | *Storage Blob Data Contributor* on the container, to you | pipeline writes |

### Permissions you need
Ability to create a resource group and storage account, and to create role assignments
(e.g. *Owner* or *User Access Administrator* on the resource group) in your subscription.

### Commands (replace `<...>`)
```bash
az login
az account set --subscription "<subscription-id>"
RG=rg-solarpulse-dev; LOC=norwayeast; SA=<globally-unique-lowercase-name>; FS=solarpulse

az group create --name $RG --location $LOC --tags project=solarpulse env=dev
az storage account create --name $SA --resource-group $RG --location $LOC \
  --kind StorageV2 --sku Standard_LRS --hns true \
  --min-tls-version TLS1_2 --https-only true \
  --allow-blob-public-access false --allow-shared-key-access false

ME=$(az ad signed-in-user show --query id -o tsv)
SCOPE=$(az storage account show --name $SA --resource-group $RG --query id -o tsv)/blobServices/default/containers/$FS
az storage fs create --name $FS --account-name $SA --auth-mode login
az role assignment create --assignee-object-id $ME --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$SCOPE"
```
Note: creating the container itself uses your data-plane permissions; if `az storage fs create`
is denied before the role assignment exists, assign the role at account scope temporarily or
create the container from the portal, then narrow the scope.

### Configure and verify
```bash
export SOLARPULSE_STORAGE_BACKEND=adls
export SOLARPULSE_ADLS_ACCOUNT_URL=https://$SA.dfs.core.windows.net
export SOLARPULSE_ADLS_FILE_SYSTEM=$FS
export SOLARPULSE_ADLS_PREFIX=dev
uv sync --all-extras
uv run solarpulse storage push                 # dry run
uv run solarpulse storage push --execute       # copy + verify
az storage fs file list --file-system $FS --account-name $SA --auth-mode login --path dev/gold -o table
uv run solarpulse analyze summary 2020-05-15 2020-06-17      # now reads gold from ADLS
SOLARPULSE_TEST_ADLS_ACCOUNT_URL=https://$SA.dfs.core.windows.net \
SOLARPULSE_TEST_ADLS_FILE_SYSTEM=$FS uv run pytest -m azure  # live adapter test
```
Expected: the summary equals the local result (same total kWh), and the live test passes.

### Cost (estimate — confirm in the Azure pricing calculator for your region)
| Driver | Our usage | Bound |
|---|---|---|
| Stored data (hot, LRS) | ~17 MB processed data + ~11 MB raw (measured locally) ≈ 0.03 GB | at a deliberately high assumption of $0.05 per GB-month: **< $0.01/month** |
| Transactions | `storage push` ≈ 40 objects ⇒ ~200 operations; each pipeline run a few hundred | at an assumed ≤ $0.10 per 10,000 operations: **< $0.01 per run** |
| Data egress | reads from your laptop over the internet | tens of MB per month: negligible, but region-dependent |

The assumptions are intentionally pessimistic because I could not query live prices (the Azure
retail-prices API is not reachable from my environment). Stage B should cost well under $1 per
month. Optional safety net:
```bash
az consumption budget create --budget-name solarpulse-dev --amount 5 --category cost \
  --time-grain monthly --start-date <YYYY-MM-01> --end-date <YYYY-MM-DD> --resource-group $RG
```

### Cleanup (removes everything in Stage B)
```bash
az group delete --name rg-solarpulse-dev --yes --no-wait
```
Deleting the resource group deletes the storage account, data and role assignments.

## Stage C — streaming and analytics (Milestone 6b)
See [azure-streaming-analytics.md](azure-streaming-analytics.md) for the design and code, and
[azure-costs.md](azure-costs.md) for what each service costs. Provisioning commands for Stage C
will be added with your approval (start with the free ADX cluster, which needs no subscription).

## Stage D — hosting the MCP server (Milestone 7)
Container Apps, Streamable HTTP with Entra ID authentication, Bicep, monitoring: see
[remote-deployment.md](remote-deployment.md) (commands, verification, cleanup) and
[security.md](security.md). Not provisioned; requires your approval.
