# CDCI Engineering Drawing Pipeline — PowerShell runner
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$Drawing,
  [Parameter(Mandatory=$true)][string]$Output,
  [Parameter()][string]$Register = "ANNEXURE-4_4224-MGDV-6-50-2004-001-C.xlsx",
  [Parameter()][string]$Sow = "ANNEXURE-2_CDC-SYMBOLS_USED_AND_NOT_USED.xlsx",
  [Parameter()][int]$Workers = 1,
  [Parameter()][switch]$Resume,
  [Parameter()][switch]$Force
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
if (-not (Test-Path $Drawing -PathType Leaf)) { throw "Drawing not found: $Drawing" }
if (-not (Test-Path $Register -PathType Leaf)) { throw "Register not found: $Register" }
if (-not (Test-Path $Sow -PathType Leaf)) { throw "SOW workbook not found: $Sow" }
if (-not ($env:GEMINI_KEY -or $env:GOOGLE_API_KEY -or $env:GEMINI_API_KEY)) {
  throw "Set GEMINI_KEY (or GOOGLE_API_KEY) in the environment before running."
}
$Out = [System.IO.Path]::GetFullPath($Output)
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$env:CDCI_WORKER_ID = ""
$env:CDCI_LEASE_TOKEN = ""
$Steps = @(
  @{Name="format/title"; Script="stages/step1_format_detect.py"; Required=@("drawing_context.json")},
  @{Name="title block"; Script="stages/step2_title_block.py"; Required=@("title_block_context.json")},
  @{Name="cloud detection"; Script="stages/step2b_cloud_detection.py"; Required=@("outer_clouds_v2.json")},
  @{Name="notes"; Script="stages/step3_notes_agent.py"; Required=@("notes_context.json")},
  @{Name="SOW memory"; Script="stages/step4_sow_agent.py"; Required=@("sow_symbol_memory.json")},
  @{Name="table extraction"; Script="stages/step6_table_agent.py"; Required=@("tables_context.json")}
)
function Invoke-Step([string]$Name,[string]$Script,[string[]]$Arguments,[string[]]$Required) {
  $Missing = @($Required | Where-Object { -not (Test-Path (Join-Path $Out $_) -PathType Leaf) })
  if ($Resume -and -not $Force -and $Missing.Count -eq 0) {
    Write-Host "RESUME SKIP: $Name"
    return
  }
  $Attempt = 0
  do {
    $Attempt++
    Write-Host "RUN: $Name (attempt $Attempt)"
    & python $Script @Arguments
    $Exit = $LASTEXITCODE
    if ($Exit -eq 0) {
      $Missing = @($Required | Where-Object { -not (Test-Path (Join-Path $Out $_) -PathType Leaf) })
      if ($Missing.Count -eq 0) { return }
      $Exit = 2
      Write-Warning "Missing expected outputs: $($Missing -join ', ')"
    }
    if ($Attempt -lt 2) { Start-Sleep -Seconds ([Math]::Min(5 * $Attempt,10)) }
  } while ($Attempt -lt 2)
  throw "Step '$Name' failed (exit $Exit). See generated logs in $Out"
}
# Step-specific CLI calls match the current stage script contracts.
Invoke-Step "Format detection" "stages/step1_format_detect.py" @($Drawing,"--out",$Out) @("drawing_context.json")
Invoke-Step "Title and revision" "stages/step2_title_block.py" @("--context",(Join-Path $Out "drawing_context.json")) @("title_block_context.json")
Invoke-Step "Revision clouds" "stages/step2b_cloud_detection.py" @($Drawing,"--out",$Out) @("outer_clouds_v2.json")
Invoke-Step "Notes" "stages/step3_notes_agent.py" @("--context",(Join-Path $Out "drawing_context.json")) @("notes_context.json")
Invoke-Step "SOW memory" "stages/step4_sow_agent.py" @("build","--excel",$Sow,"--out",$Out,"--skip-vision","--context",(Join-Path $Out "drawing_context.json")) @("sow_symbol_memory.json")
Invoke-Step "Table extraction" "stages/step6_table_agent.py" @("--context",(Join-Path $Out "drawing_context.json")) @("tables_context.json")
Invoke-Step "Candidates" "stages/step5a_candidate_extraction.py" @("--context",(Join-Path $Out "drawing_context.json"),"--workers",$Workers,"--out",$Out,"--force-full-drawing") @("step5a_candidates.json")
Copy-Item (Join-Path $Out "step5a_candidates.json") (Join-Path $Out "step5a_candidates_full.json") -Force
Invoke-Step "Geometry" "stages/step5b_geometric_association.py" @("--candidates",(Join-Path $Out "step5a_candidates_full.json"),"--image",$Drawing,"--out",$Out) @("step5b_associations.json")
Copy-Item (Join-Path $Out "step5b_associations.json") (Join-Path $Out "step5b_associations_full.json") -Force
Invoke-Step "Hierarchy graph" "stages/step5b2_hierarchy.py" @("--associations",(Join-Path $Out "step5b_associations_full.json"),"--image",$Drawing,"--context",(Join-Path $Out "drawing_context.json"),"--out",$Out) @("step5b2_hierarchy.json")
Copy-Item (Join-Path $Out "step5b2_hierarchy.json") (Join-Path $Out "step5b2_hierarchy_full.json") -Force
Invoke-Step "Hierarchy deliverables" "stages/step9_hierarchy_deliverables.py" @("--hierarchy",(Join-Path $Out "step5b2_hierarchy_full.json"),"--context",(Join-Path $Out "drawing_context.json"),"--out",$Out) @("final_hierarchy.xlsx","hierarchy_viewer.html","hierarchy_graph.html")
Invoke-Step "Validation" "stages/step5c_validation_engine.py" @("--associations",(Join-Path $Out "step5b_associations_full.json"),"--register",$Register,"--notes",(Join-Path $Out "notes_context.json"),"--out",$Out) @("step5c_validated.json")
Invoke-Step "Deduplication" "stages/step5d_duplicate_resolution.py" @("--validated",(Join-Path $Out "step5c_validated.json"),"--out",$Out) @("step5d_deduped.json","step5_final_output.json")
Invoke-Step "CEDM normalization" "stages/step7_cedm_normalizer.py" @("--final",(Join-Path $Out "step5_final_output.json"),"--context",(Join-Path $Out "drawing_context.json"),"--out",$Out,"--project","CDCI","--hierarchy",(Join-Path $Out "step5b2_hierarchy_full.json")) @("step7_cedm_output.json")
Invoke-Step "Confidence routing" "stages/step8_confidence_router.py" @("--cedm",(Join-Path $Out "step7_cedm_output.json"),"--context",(Join-Path $Out "drawing_context.json"),"--out",$Out) @("final_tags.xlsx","human_review_queue.json","audit_log.json")
Invoke-Step "Coverage report" "stages/eval_coverage.py" @("--candidates",(Join-Path $Out "step5a_candidates.json"),"--register",$Register,"--image",$Drawing,"--out",$Out) @("eval_coverage_report.json")
Invoke-Step "Annexure comparison" "stages/compare_final_vs_annexure4.py" @("--final",(Join-Path $Out "final_tags.xlsx"),"--register",$Register,"--out",(Join-Path $Out "final_tags_vs_annexure4.xlsx")) @("final_tags_vs_annexure4.xlsx")
Invoke-Step "Visualization" "stages/stage_visualizer.py" @("--candidates",(Join-Path $Out "step5a_candidates.json"),"--deduped",(Join-Path $Out "step5d_deduped.json"),"--sow",(Join-Path $Out "sow_symbol_memory.json"),"--image",$Drawing,"--out",(Join-Path $Out "stages")) @()
Write-Host "PIPELINE COMPLETE: $(Join-Path $Out 'final_tags.xlsx')"
