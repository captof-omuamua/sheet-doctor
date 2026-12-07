# Renders parts of the generated workbook to PNG using a locally installed Excel (optional, Windows only).
# usage: powershell -File scripts\excel_screenshots.ps1 -Workbook out\messy_sales_cleaned.xlsx -OutDir docs\img
param([string]$Workbook, [string]$OutDir)
$ErrorActionPreference = "Stop"
$out = (Resolve-Path $OutDir).Path
$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false; $xl.DisplayAlerts = $false
try {
  $wb = $xl.Workbooks.Open((Resolve-Path $Workbook).Path)
  # native charts, exported exactly as Excel draws them
  foreach ($sn in @("Summary", "Monthly trend", "Variance vs previous month")) {
    $ws = $wb.Worksheets.Item($sn); $i = 0
    foreach ($co in $ws.ChartObjects()) {
      $i++
      $co.Chart.Export((Join-Path $out ("excel_chart_" + ($sn -replace '\W+', '_').ToLower() + "_$i.png"))) | Out-Null
    }
  }
  # cell ranges via clipboard picture
  foreach ($j in @(@("Issues", "A1:H30", "excel_issues"), @("Summary", "A1:D40", "excel_summary_tables"), @("Orders (clean)", "A1:J28", "excel_cleaned_orders"))) {
    $ws = $wb.Worksheets.Item($j[0]); $ws.Activate()
    $rng = $ws.Range($j[1]); $rng.Select()
    $rng.CopyPicture(1, 2); Start-Sleep -Milliseconds 800
    $co = $ws.ChartObjects().Add(0, 0, $rng.Width, $rng.Height); $co.Activate()
    $co.Chart.Paste(); Start-Sleep -Milliseconds 400
    $co.Chart.Export((Join-Path $out ($j[2] + ".png"))) | Out-Null
    $co.Delete()
  }
  $wb.Close($false)
} finally { $xl.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($xl) }
