# iw escapes non-printable SSID bytes. Skip escaped and hidden names for now.
BEGIN { if (!allowed) allowed=" 2412 2417 2422 2427 2432 2437 2442 2447 2452 2457 2462 " }
function emit() {
    if (!ssid || !rsn || !psk || !ccmp || !index(allowed, " " freq " ")) return
    if (length(ssid)>32 || ssid ~ /[^ -~]/ || index(ssid,"\\")) return
    if (!(ssid in seen) || signal>seen[ssid]) {
        seen[ssid]=signal
        channel[ssid]=freq
    }
}
/^BSS / { emit(); ssid=""; rsn=psk=ccmp=freq=0; signal=-200 }
/^\tfreq: / { freq=$2+0 }
/^\tsignal: / { signal=$2+0 }
/^\tSSID: / { ssid=substr($0,8) }
/^\tRSN:/ { rsn=1 }
rsn && /Authentication suites:.* PSK( |$)/ { psk=1 }
rsn && /Pairwise ciphers:.* CCMP( |$)/ { ccmp=1 }
END {
    emit()
    for (s in seen) printf "%d\t%d\t%s\n",seen[s],channel[s],s
}
