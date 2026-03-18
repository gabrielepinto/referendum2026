$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$dataRoot = Join-Path $repoRoot 'dati'
$processedRoot = Join-Path $repoRoot 'data_processed'
$rawSectionRoot = Join-Path $processedRoot 'sezione_raw\risultati_elettorali'
$outputRoot = Join-Path $processedRoot 'maps'
$turnoutCsvRoot = Join-Path $outputRoot 'turnout_csv'
$geojsonRoot = Join-Path $outputRoot 'geojson_turnout'

$null = New-Item -ItemType Directory -Force -Path $outputRoot
$null = New-Item -ItemType Directory -Force -Path $turnoutCsvRoot
$null = New-Item -ItemType Directory -Force -Path $geojsonRoot

Add-Type -AssemblyName System.IO.Compression.FileSystem

function Get-GeojsonFeatureCount {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Path
    )

    return ([regex]::Matches((Get-Content $Path -Raw), '"type"\s*:\s*"Feature"')).Count
}

function Get-NationalTurnoutRows {
    param(
        [Parameter(Mandatory = $true)]
        [string] $ZipPath
    )

    $zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path $ZipPath))

    try {
        $entry = $zip.GetEntry('Europee_Votanti_ITALIA_LivSez.csv')
        if (-not $entry) {
            throw 'Europee_Votanti_ITALIA_LivSez.csv not found in zip archive.'
        }

        $reader = New-Object System.IO.StreamReader($entry.Open())

        try {
            return $reader.ReadToEnd() | ConvertFrom-Csv -Delimiter ';'
        }
        finally {
            $reader.Close()
        }
    }
    finally {
        $zip.Dispose()
    }
}

function Get-GeojsonObject {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Path
    )

    return Get-Content $Path -Raw | ConvertFrom-Json
}

function Get-SectionTurnoutFromLocalCsv {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Path
    )

    if (-not (Test-Path $Path)) {
        return @{}
    }

    $rows = Import-Csv $Path
    $lookup = @{}

    foreach ($row in $rows) {
        if (-not $row.SEZIONE) {
            continue
        }

        $section = Get-NormalizedSectionId -Value $row.SEZIONE
        if (-not $section) {
            continue
        }

        $turnout = $null

        if ($row.PSObject.Properties.Name -contains 'AFFLUENZA' -and $row.AFFLUENZA -ne '') {
            $turnout = [double]($row.AFFLUENZA -replace ',', '.')
        }

        $lookup[$section] = [pscustomobject]@{
            turnout_pct = $turnout
            source = 'local_city_csv'
        }
    }

    return $lookup
}

function ConvertTo-NullableDouble {
    param(
        [string] $Value
    )

    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $null
    }

    return [double]($Value -replace ',', '.')
}

function ConvertTo-NullableInt {
    param(
        [string] $Value
    )

    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $null
    }

    return [int][double]($Value -replace ',', '.')
}

function Get-NormalizedSectionId {
    param(
        [Parameter(Mandatory = $true)]
        $Value
    )

    $raw = [string]$Value
    $match = [regex]::Match($raw, '\d+')

    if (-not $match.Success) {
        return $null
    }

    return [string]([int]$match.Value)
}

if (-not (Test-Path $rawSectionRoot)) {
    $outDir = Join-Path $processedRoot 'sezione_raw'
    $null = New-Item -ItemType Directory -Force -Path $outDir
    & 'C:\Program Files\WinRAR\UnRAR.exe' x -o+ (Join-Path $dataRoot 'dati_per_sezione\risultati_elettorali.rar') $outDir | Out-Null
}

$nationalTurnoutRows = Get-NationalTurnoutRows -ZipPath (Join-Path $dataRoot 'dati_per_comune\europee-20240609.zip')

$citySourceMap = @{
    'bologna' = 'BOLOGNA'
    'firenze' = 'FIRENZE'
    'genova' = 'GENOVA'
    'milano' = 'MILANO'
    'napoli' = 'NAPOLI'
    'palermo' = 'PALERMO'
    'rimini' = 'RIMINI'
    'roma' = 'ROMA'
    'taranto' = 'TARANTO'
    'torino' = 'TORINO'
    'reggiocalabria' = $null
}

$coverageRows = New-Object System.Collections.Generic.List[object]

Get-ChildItem (Join-Path $dataRoot 'dati_per_sezione\geoframes') -Filter '*.geojson' |
    Sort-Object Name |
    ForEach-Object {
        $citySlug = $_.BaseName -replace '^precincts_', '' -replace '_bulding$', ''
        $comuneName = $citySourceMap[$citySlug]
        $geojson = Get-GeojsonObject -Path $_.FullName

        $geoSections = @{}
        foreach ($feature in $geojson.features) {
            $section = Get-NormalizedSectionId -Value $feature.properties.SEZIONE
            if (-not $section) {
                continue
            }

            $geoSections[$section] = $true
        }

        $localCsvPath = Join-Path $rawSectionRoot "$citySlug\europee_2024.csv"
        $localTurnoutLookup = Get-SectionTurnoutFromLocalCsv -Path $localCsvPath

        $nationalRowsForCity = @()
        if ($comuneName) {
            $nationalRowsForCity = $nationalTurnoutRows | Where-Object { $_.COMUNE -eq $comuneName }
        }

        $nationalLookup = @{}
        foreach ($row in $nationalRowsForCity) {
            $section = Get-NormalizedSectionId -Value $row.SEZIONE
            if (-not $section) {
                continue
            }

            $electors = ConvertTo-NullableInt -Value $row.ELETTORI
            $votersFinal = ConvertTo-NullableInt -Value $row.VOTANTI_QUARTA
            $turnoutPct = if ($electors -and $votersFinal -ne $null -and $electors -ne 0) {
                [math]::Round(($votersFinal / $electors) * 100, 2)
            }
            else {
                $null
            }

            $nationalLookup[$section] = [pscustomobject]@{
                turnout_pct = $turnoutPct
                electors_total = $electors
                voters_final = $votersFinal
                source = 'national_section_turnout_zip'
            }
        }

        $turnoutRows = New-Object System.Collections.Generic.List[object]
        $matchedCount = 0

        foreach ($feature in $geojson.features) {
            $section = Get-NormalizedSectionId -Value $feature.properties.SEZIONE
            if (-not $section) {
                continue
            }

            $match = $null

            if ($nationalLookup.ContainsKey($section)) {
                $match = $nationalLookup[$section]
            }
            elseif ($localTurnoutLookup.ContainsKey($section)) {
                $match = $localTurnoutLookup[$section]
            }

            if ($match) {
                $matchedCount += 1
            }

            $feature | Add-Member -NotePropertyName turnout_pct -NotePropertyValue $(if ($match) { $match.turnout_pct } else { $null }) -Force
            $feature | Add-Member -NotePropertyName electors_total -NotePropertyValue $(if ($match -and $match.PSObject.Properties.Name -contains 'electors_total') { $match.electors_total } else { $null }) -Force
            $feature | Add-Member -NotePropertyName voters_final -NotePropertyValue $(if ($match -and $match.PSObject.Properties.Name -contains 'voters_final') { $match.voters_final } else { $null }) -Force
            $feature | Add-Member -NotePropertyName turnout_source -NotePropertyValue $(if ($match) { $match.source } else { $null }) -Force

            $turnoutRows.Add([pscustomobject]@{
                city = $citySlug
                comune_source = $comuneName
                section = [int]$section
                turnout_pct = if ($match) { $match.turnout_pct } else { $null }
                electors_total = if ($match -and $match.PSObject.Properties.Name -contains 'electors_total') { $match.electors_total } else { $null }
                voters_final = if ($match -and $match.PSObject.Properties.Name -contains 'voters_final') { $match.voters_final } else { $null }
                source = if ($match) { $match.source } else { $null }
                geometry_present = $true
            })
        }

        $turnoutRows |
            Sort-Object section |
            Export-Csv -Path (Join-Path $turnoutCsvRoot "${citySlug}_turnout_europee_2024.csv") -NoTypeInformation -Encoding utf8

        $geojson |
            ConvertTo-Json -Depth 100 -Compress |
            Set-Content -Path (Join-Path $geojsonRoot "precincts_${citySlug}_turnout_europee_2024.geojson") -Encoding utf8

        $coverageRows.Add([pscustomobject]@{
            city = $citySlug
            comune_source = $comuneName
            geojson_features = $geoSections.Count
            national_rows = $nationalRowsForCity.Count
            local_turnout_rows = $localTurnoutLookup.Count
            matched_features = $matchedCount
            match_rate = if ($geoSections.Count -gt 0) { [math]::Round(($matchedCount / $geoSections.Count) * 100, 2) } else { 0 }
            coverage_note = if (-not $comuneName) {
                'no source mapping configured'
            }
            elseif ($matchedCount -eq 0) {
                'no section match found'
            }
            elseif ($matchedCount -lt $geoSections.Count) {
                'partial match'
            }
            else {
                'full match'
            }
        })
    }

$coverageRows |
    Sort-Object city |
    Export-Csv -Path (Join-Path $outputRoot 'turnout_map_coverage.csv') -NoTypeInformation -Encoding utf8
