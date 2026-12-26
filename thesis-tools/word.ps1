# Word makes the table of contents and the lists of figures and tables of a built thesis again, saves it and exports the PDF (spec 012, build.py).
# It only works in a Word it started itself: the one the author has open is not touched.
param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Updated, [Parameter(Mandatory)][string]$Pdf)
$ErrorActionPreference = 'Stop'
$discard = 0  # wdDoNotSaveChanges
$failed = $false
$ours = $false
$running = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$word = New-Object -ComObject Word.Application
$started = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id | Where-Object { $running -notcontains $_ })
try {
    if ($started.Count -eq 0 -or $word.Documents.Count -ne 0) { throw 'this is not a new Word: the one that is running is not touched' }
    $ours = $true
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3  # no macros
    $doc = $word.Documents.Open($Source, $false, $false, $false)
    $lists = 0
    foreach ($pass in 1, 2) {  # a list that grows moves the pages it points to
        for ($i = $doc.Fields.Count; $i -ge 1; $i--) {
            $field = $doc.Fields.Item($i)
            # wdFieldTOC only: captions and references carry the builder's numbers, and updating the others would edit chapters kept from v13
            if ($field.Type -eq 13) { [void]$field.Update(); $lists++ }
        }
        $doc.Repaginate()
    }
    if (-not $lists) { throw 'no table of contents or list was found to update' }
    $doc.SaveAs2($Updated, 16)  # wdFormatDocumentDefault (.docx)
    $doc.ExportAsFixedFormat($Pdf, 17)  # wdExportFormatPDF
    "Microsoft Word $($word.Build)"
}
catch {
    $failed = $true
    [Console]::Error.WriteLine($_.Exception.Message.Replace($env:USERPROFILE, '<user>'))
}
finally {
    if ($ours) {
        try {
            $word.NormalTemplate.Saved = $true
            $word.Quit([ref]$discard)  # no separate Close: Word can leave while the document closes
        }
        catch {
            $started | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
        }
    }
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($word)
}
if ($failed) { exit 1 }
