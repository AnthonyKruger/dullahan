#!/bin/sh
# USB gadget helpers. The path arguments also allow tests to use fixtures.

prepare_acm_gadget()
{
    gadget_path=$1
    function_path=$gadget_path/functions/acm.shell
    configuration_path=$gadget_path/configs/c.1

    mkdir -p "$gadget_path" ||
        return 1
    # Use the Linux gadget serial ACM development IDs and CDC class.
    printf '0x0525\n' > "$gadget_path/idVendor" &&
        printf '0xa4a7\n' > "$gadget_path/idProduct" &&
        printf '0x0200\n' > "$gadget_path/bcdUSB" &&
        printf '0x0100\n' > "$gadget_path/bcdDevice" &&
        printf '0x02\n' > "$gadget_path/bDeviceClass" ||
        return 1

    mkdir -p "$gadget_path/strings/0x409" "$configuration_path/strings/0x409"         "$function_path" ||
        return 1
    printf 'RH3 Linux development\n' > "$gadget_path/strings/0x409/manufacturer" &&
        printf 'Armor 8 Pro headless shell\n' > "$gadget_path/strings/0x409/product" &&
        printf 'USB serial shell\n' > "$configuration_path/strings/0x409/configuration" &&
        printf '500\n' > "$configuration_path/MaxPower" ||
        return 1

    if [ ! -L "$configuration_path/acm.shell" ]; then
        ln -s "$function_path" "$configuration_path/acm.shell" || return 1
    fi
}

select_udc()
{
    controller_directory=$1
    if [ -e "$controller_directory/musb-hdrc" ]; then
        printf '%s\n' musb-hdrc
        return 0
    fi
    for candidate in "$controller_directory"/*; do
        if [ -e "$candidate" ]; then
            printf '%s\n' "${candidate##*/}"
            return 0
        fi
    done
    return 1
}

bind_gadget()
{
    printf '%s\n' "$2" > "$1/UDC"
}

acm_port_number()
{
    port_file=$1/functions/acm.shell/port_num
    port_number=0
    if [ -r "$port_file" ]; then
        read -r port_number < "$port_file" || return 1
    fi
    case $port_number in ''|*[!0-9]*) return 1 ;; esac
    printf '%s\n' "$port_number"
}

create_tty_node()
{
    tty_device=$3/$1
    tty_metadata=$2/$1/dev
    [ -c "$tty_device" ] && return 0
    [ -r "$tty_metadata" ] || return 1
    IFS=: read -r tty_major tty_minor < "$tty_metadata" || return 1
    case $tty_major in ''|*[!0-9]*) return 1 ;; esac
    case $tty_minor in ''|*[!0-9]*) return 1 ;; esac
    mknod -m 0600 "$tty_device" c "$tty_major" "$tty_minor"
}
