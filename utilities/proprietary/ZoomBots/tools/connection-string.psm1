Set-StrictMode -Version Latest

function New-ZoomConnectionString {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [Alias('ZOOM_MEETING_SDK_KEY')]
        [string]$ClientKey,
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [Alias('ZOOM_MEETING_SDK_SECRET')]
        [string]$ClientSecret,
        [Parameter(Mandatory = $true)]
        [ValidatePattern('^[0-9]{9,11}$')]
        [Alias('ZOOM_MEETING_NUMBER')]
        [string]$MeetingId,
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [Alias('ZOOM_MEETING_PASSWORD')]
        [string]$MeetingPassword
    )

    $utf8 = [System.Text.UTF8Encoding]::new($false, $true)
    $parts = @('zoom1')
    foreach ($value in @($ClientKey, $ClientSecret, $MeetingId, $MeetingPassword)) {
        if ($value.Contains([string][char]0)) {
            throw 'Connection string fields cannot contain a null character.'
        }
        $parts += [Convert]::ToBase64String($utf8.GetBytes($value))
    }
    return $parts -join '|'
}

function ConvertFrom-ZoomConnectionString {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [string]$ConnectionString
    )

    $parts = $ConnectionString -split '\|'
    if ($parts.Count -ne 5 -or $parts[0] -cne 'zoom1') {
        throw 'Invalid Zoom connection string: expected zoom1 and four Base64 fields separated by |.'
    }
    $utf8 = [System.Text.UTF8Encoding]::new($false, $true)
    $values = @()
    foreach ($part in $parts[1..4]) {
        try {
            $value = $utf8.GetString([Convert]::FromBase64String($part))
        } catch [System.FormatException] {
            throw 'Invalid Zoom connection string: a field is not valid Base64.'
        } catch [System.Text.DecoderFallbackException] {
            throw 'Invalid Zoom connection string: a field is not valid UTF-8.'
        }
        if ([string]::IsNullOrEmpty($value) -or $value.Contains([string][char]0)) {
            throw 'Invalid Zoom connection string: fields must be nonempty and cannot contain a null character.'
        }
        $values += $value
    }
    if ($values[2] -cnotmatch '^[0-9]{9,11}$') {
        throw 'Invalid Zoom connection string: meeting ID must contain 9-11 digits.'
    }
    return [pscustomobject]@{
        ZOOM_MEETING_SDK_KEY = $values[0]
        ZOOM_MEETING_SDK_SECRET = $values[1]
        ZOOM_MEETING_NUMBER = $values[2]
        ZOOM_MEETING_PASSWORD = $values[3]
    }
}

Export-ModuleMember -Function New-ZoomConnectionString, ConvertFrom-ZoomConnectionString
