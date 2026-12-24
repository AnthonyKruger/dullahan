# Read-only summary of the most recent gauge history, newest first.
# Extrapolate only from uninterrupted discharge on battery for five minutes.
function value(key, i) {
    for (i=1; i<=NF; i++) if (index($i,key "=")==1) return substr($i,length(key)+2)
    return "?"
}
{
    t=value("t"); soc=value("estimated_percent"); net=value("net_mAh")
    current=value("uA"); cap=value("assumed_mAh"); source=value("anchor")
    if (t !~ /^[0-9]+$/ || soc !~ /^[0-9]+[.][0-9]+$/ || soc+0>100 ||
        net !~ /^-?[0-9]+[.][0-9]+$/ || cap !~ /^[1-9][0-9]*$/ ||
        source !~ /^(usb-rest|usb-peak|discharge)$/) exit
    if (NR==1) {
        if (now<t+0 || now-t>12) exit
        valid=1; first=t; last=t; percent=soc; end_net=net; capacity=cap; anchor=source
    }
    if (offline!=1 || current !~ /^-[0-9]+$/ || cap!=capacity || source!=anchor ||
        (NR>1 && (last-t<=0 || last-t>7))) exit
    last=t
    if (first-t>=300) {
        ma=(net-end_net)*3600/(first-t)
        if (ma>=10) minutes=int(60*capacity*percent/(100*ma))
        exit
    }
}
END {
    if (!valid) { print "estimated_percent=unknown runtime_min=unknown"; exit }
    printf "estimated_percent=%s anchor=%s assumed_mAh=%s runtime_min=%s confidence=low\n", \
        percent,anchor,capacity,(minutes=="" ? "unknown" : minutes)
}
