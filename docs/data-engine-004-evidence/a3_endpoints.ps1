"""A3 endpoint checks against the live verify backend."""
$ErrorActionPreference = 'Stop'
$base = "http://127.0.0.1:18099"
$out = New-Object System.Text.StringBuilder
function Log($s) { [void]$out.AppendLine($s) }

# 1. health
$h = Invoke-RestMethod "$base/api/health"
Log "== health: version=$($h.version) source=$($h.source_id) schema=$($h.schema_version) mode=$($h.mode)"

# 2. schema
$s = Invoke-RestMethod "$base/api/v2/schema"
Log "== v2/schema: schema_version=$($s.schema_version) catalog_tables=$($s.catalog_tables)"

# 3. business_category filter: profession_knowledge
$t0 = Get-Date
$r = Invoke-RestMethod "$base/api/v2/staging/assets?business_category=profession_knowledge&page_size=100"
$ms1 = [math]::Round(((Get-Date) - $t0).TotalMilliseconds)
Log "== filter profession_knowledge: total=$($r.total) ms=$ms1"
$r.items | ForEach-Object { if ($_.local_id -in @('SKILLENT-200022E06121','SKILLENT-3A2FF9D08501')) { Log "   hit $($_.local_id) name=$($_.name) biz=$($_.business_category)" } }

# 4. blueprint filter
$r2 = Invoke-RestMethod "$base/api/v2/staging/assets?business_category=blueprint&page_size=100"
Log "== filter blueprint: total=$($r2.total)"
$hit = $r2.items | Where-Object { $_.local_id -eq 'SKILLENT-6E35C6F583A4' }
if ($hit) { Log "   hit $($hit.local_id) name=$($hit.name) biz=$($hit.business_category)" }

# 5. Chinese name search
$r3 = Invoke-RestMethod "$base/api/v2/staging/assets?q=$([uri]::EscapeDataString('基础电磁原理'))"
Log "== q=基础电磁原理: total=$($r3.total) first=$($r3.items[0].local_id) biz=$($r3.items[0].business_category) name=$($r3.items[0].name)"

# 6. chapter filter
$r4 = Invoke-RestMethod "$base/api/v2/staging/assets?kind=growth_event&chapter=104&page_size=5"
Log "== kind=growth_event chapter=104: total=$($r4.total)"

# 7. pagination
$r5 = Invoke-RestMethod "$base/api/v2/staging/assets?kind=entity_candidate&page=2&page_size=50"
Log "== pagination page=2: total=$($r5.total) page=$($r5.page) items=$($r5.items.Count)"

# 8. detail + revisions of the 3 assets
foreach ($aid in @('a_0c0f63de43dcc9d1f23c6a39e60b378c','a_d3566802ea5a23e5b9d756fe823cc3b7','a_b5ffd090ae9935d746ce14c39badc9f0')) {
    $d = Invoke-RestMethod "$base/api/v2/staging/assets/$aid"
    $rev = Invoke-RestMethod "$base/api/v2/staging/assets/$aid/revisions"
    Log "== detail $($d.asset.local_id): biz=$($d.asset.business_category) kind=$($d.asset.kind) revisions=$($rev.total) disp=$($rev.revisions[0].disposition)"
    Log "   original_payload.entity_kind=$($d.asset.original_payload.payload.entity_kind)"
}

# 9. facets stats timing
$t1 = Get-Date
$f = Invoke-RestMethod "$base/api/v2/catalog/facets"
$ms2 = [math]::Round(((Get-Date) - $t1).TotalMilliseconds)
$sum = ($f.staging.by_business_category | Measure-Object -Property count -Sum).Sum
Log "== facets: ms=$ms2 staging_total=$($f.staging.total) biz_sum=$sum"
$f.staging.by_business_category | ForEach-Object { Log ("   {0}: {1}" -f $_.key, $_.count) }

# 10. unfiltered list timing
$t2 = Get-Date
$r6 = Invoke-RestMethod "$base/api/v2/staging/assets?page=1&page_size=50"
$ms3 = [math]::Round(((Get-Date) - $t2).TotalMilliseconds)
Log "== unfiltered list: ms=$ms3 total=$($r6.total)"

# 11. observation/source endpoints (source evidence reading)
$o = Invoke-RestMethod "$base/api/v2/observations?limit=3"
Log "== observations: total=$($o.total) items=$($o.items.Count)"

Set-Content -Path "HMS-Temp-Data\a3_endpoints.txt" -Value $out.ToString() -Encoding utf8
Write-Output "written HMS-Temp-Data/a3_endpoints.txt"
