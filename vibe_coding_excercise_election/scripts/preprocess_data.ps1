$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$dataRoot = Join-Path $repoRoot 'dati'
$outputRoot = Join-Path $repoRoot 'data_processed'

$null = New-Item -ItemType Directory -Force -Path $outputRoot
$null = New-Item -ItemType Directory -Force -Path (Join-Path $outputRoot 'comune')
$null = New-Item -ItemType Directory -Force -Path (Join-Path $outputRoot 'metadata')

Add-Type -AssemblyName System.IO.Compression.FileSystem

function ConvertTo-SnakeCase {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Value
    )

    $normalized = $Value.Trim().ToLowerInvariant()
    $normalized = $normalized -replace '[^a-z0-9]+', '_'
    $normalized = $normalized -replace '^_+', ''
    $normalized = $normalized -replace '_+$', ''

    if ([string]::IsNullOrWhiteSpace($normalized)) {
        return 'col'
    }

    return $normalized
}

function Get-UniqueHeaders {
    param(
        [Parameter(Mandatory = $true)]
        [string[]] $Headers
    )

    $seen = @{}
    $result = New-Object System.Collections.Generic.List[string]

    foreach ($header in $Headers) {
        $candidate = ConvertTo-SnakeCase -Value $header

        if ($seen.ContainsKey($candidate)) {
            $seen[$candidate] += 1
            $candidate = '{0}_{1}' -f $candidate, $seen[$candidate]
        }
        else {
            $seen[$candidate] = 0
        }

        $result.Add($candidate)
    }

    return $result.ToArray()
}

function ConvertFrom-ZipEntryCsv {
    param(
        [Parameter(Mandatory = $true)]
        [string] $ZipPath,
        [Parameter(Mandatory = $true)]
        [string] $EntryName,
        [Parameter(Mandatory = $true)]
        [string] $OutputPath,
        [Parameter(Mandatory = $true)]
        [hashtable] $RenameMap,
        [Parameter(Mandatory = $false)]
        [hashtable] $StaticColumns = @{}
    )

    $zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path $ZipPath))

    try {
        $entry = $zip.GetEntry($EntryName)
        if (-not $entry) {
            throw "Entry '$EntryName' not found in '$ZipPath'."
        }

        $reader = New-Object System.IO.StreamReader($entry.Open())

        try {
            $csvContent = $reader.ReadToEnd()
        }
        finally {
            $reader.Close()
        }

        $rows = $csvContent | ConvertFrom-Csv -Delimiter ';'
        $normalizedRows = New-Object System.Collections.Generic.List[object]

        foreach ($row in $rows) {
            $ordered = [ordered]@{}

            foreach ($sourceColumn in $row.PSObject.Properties.Name) {
                $targetColumn = if ($RenameMap.ContainsKey($sourceColumn)) {
                    $RenameMap[$sourceColumn]
                }
                else {
                    ConvertTo-SnakeCase -Value $sourceColumn
                }

                $ordered[$targetColumn] = $row.$sourceColumn
            }

            foreach ($key in $StaticColumns.Keys) {
                $ordered[$key] = $StaticColumns[$key]
            }

            $normalizedRows.Add([pscustomobject] $ordered)
        }

        $normalizedRows | Export-Csv -Path $OutputPath -NoTypeInformation -Encoding utf8
    }
    finally {
        $zip.Dispose()
    }
}

function Get-GeojsonFeatureCount {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Path
    )

    return ([regex]::Matches((Get-Content $Path -Raw), '"type"\s*:\s*"Feature"')).Count
}

$europeeRenameMap = @{
    'DATA_ELEZIONE' = 'election_date'
    'DESCCIRCEUROPEA' = 'circoscrizione'
    'DESCREGIONE' = 'regione'
    'DESCPROVINCIA' = 'provincia'
    'DESCCOMUNE' = 'comune'
    'ELETTORI' = 'electors_total'
    'ELETTORI_M' = 'electors_male'
    'ELETTORI_F' = 'electors_female'
    'VOTANTI' = 'turnout_total'
    'VOTANTI_M' = 'turnout_male'
    'VOTANTI_F' = 'turnout_female'
    'NUMSCHEDEBIANCHE' = 'blank_ballots'
    'NUMSCHEDECONTESTAT' = 'contested_ballots'
    'DESCLISTA' = 'list_name'
    'NUMVOTI' = 'votes'
}

$cameraRenameMap = @{
    'DATAELEZIONE' = 'election_date'
    'CODTIPOELEZIONE' = 'election_code'
    'CIRC-REG' = 'circoscrizione'
    'COLLPLURI' = 'collegio_plurinominale'
    'COLLUNINOM' = 'collegio_uninominale'
    'COMUNE' = 'comune'
    'ELETTORITOT' = 'electors_total'
    'ELETTORIM' = 'electors_male'
    'VOTANTITOT' = 'turnout_total'
    'VOTANTIM' = 'turnout_male'
    'SKBIANCHE' = 'blank_ballots'
    'VOTILISTA' = 'votes_list'
    'DESCRLISTA' = 'list_name'
    'COGNOME' = 'candidate_surname'
    'NOME' = 'candidate_name'
    'LUOGONASCITA' = 'candidate_birth_place'
    'DATANASCITA' = 'candidate_birth_date'
    'SESSO' = 'candidate_gender'
    'VOTICANDIDATO' = 'votes_candidate'
}

ConvertFrom-ZipEntryCsv `
    -ZipPath (Join-Path $dataRoot 'dati_per_comune\europee-20240609.zip') `
    -EntryName 'EUROPEE_ITALIA_LivComune.csv' `
    -OutputPath (Join-Path $outputRoot 'comune\europee_2024_comune_normalized.csv') `
    -RenameMap $europeeRenameMap `
    -StaticColumns @{
        source_file = 'EUROPEE_ITALIA_LivComune.csv'
        election_type = 'europee'
        geo_level = 'comune'
    }

ConvertFrom-ZipEntryCsv `
    -ZipPath (Join-Path $dataRoot 'dati_per_comune\camera-20220925(1).zip') `
    -EntryName 'Camera_Italia_LivComune.csv' `
    -OutputPath (Join-Path $outputRoot 'comune\camera_2022_comune_normalized.csv') `
    -RenameMap $cameraRenameMap `
    -StaticColumns @{
        source_file = 'Camera_Italia_LivComune.csv'
        election_type = 'camera'
        geo_level = 'comune'
    }

$anagraficaPath = Join-Path $dataRoot 'dati_per_sezione\anagrafica_completa_all_cities.csv'
$anagraficaRows = Import-Csv $anagraficaPath
$headerMap = @{}

foreach ($pair in [System.Linq.Enumerable]::Zip(
    [string[]] $anagraficaRows[0].PSObject.Properties.Name,
    [string[]] (Get-UniqueHeaders -Headers $anagraficaRows[0].PSObject.Properties.Name),
    [Func[string, string, object]] { param($left, $right) [pscustomobject]@{ Source = $left; Target = $right } }
)) {
    $headerMap[$pair.Source] = $pair.Target
}

$cleanAnagrafica = foreach ($row in $anagraficaRows) {
    $ordered = [ordered]@{}

    foreach ($sourceColumn in $row.PSObject.Properties.Name) {
        $ordered[$headerMap[$sourceColumn]] = $row.$sourceColumn
    }

    [pscustomobject] $ordered
}

$cleanAnagrafica | Export-Csv `
    -Path (Join-Path $outputRoot 'metadata\anagrafica_completa_all_cities_clean.csv') `
    -NoTypeInformation `
    -Encoding utf8

$coverageByCity = $cleanAnagrafica |
    Group-Object citta |
    Sort-Object Name |
    ForEach-Object {
        [pscustomobject]@{
            citta = $_.Name
            files_count = $_.Count
            election_types = (($_.Group.tipo | Sort-Object -Unique) -join '|')
            payload_types = (($_.Group.liste_sindaco_preferenze_referendum_presidente | Sort-Object -Unique) -join '|')
            years = (($_.Group.anno | Sort-Object -Unique) -join '|')
        }
    }

$coverageByCity | Export-Csv `
    -Path (Join-Path $outputRoot 'metadata\coverage_by_city.csv') `
    -NoTypeInformation `
    -Encoding utf8

$geojsonManifest = Get-ChildItem (Join-Path $dataRoot 'dati_per_sezione\geoframes') -Filter '*.geojson' |
    Sort-Object Name |
    ForEach-Object {
        $city = $_.BaseName -replace '^precincts_', '' -replace '_bulding$', ''

        [pscustomobject]@{
            city = $city
            file_name = $_.Name
            path = $_.FullName
            feature_count = Get-GeojsonFeatureCount -Path $_.FullName
            join_key = 'SEZIONE'
        }
    }

$geojsonManifest | Export-Csv `
    -Path (Join-Path $outputRoot 'metadata\geojson_manifest.csv') `
    -NoTypeInformation `
    -Encoding utf8

$summaryLines = @(
    '# Data preprocessing summary',
    '',
    'Processed on: {0}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'),
    '',
    'Generated files:',
    '- comune/europee_2024_comune_normalized.csv',
    '- comune/camera_2022_comune_normalized.csv',
    '- metadata/anagrafica_completa_all_cities_clean.csv',
    '- metadata/coverage_by_city.csv',
    '- metadata/geojson_manifest.csv',
    '',
    'Notes:',
    '- The national datasets were read directly from ZIP archives and normalized to UTF-8 CSV with snake_case headers.',
    '- The precinct geographies currently available in the repository cover 10 cities.',
    '- The file dati/dati_per_sezione/risultati_elettorali.rar was not extracted because no RAR utility is available in the current environment.'
)

Set-Content -Path (Join-Path $outputRoot 'README.md') -Value $summaryLines -Encoding utf8
