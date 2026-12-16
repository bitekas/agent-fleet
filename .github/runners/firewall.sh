#!/usr/bin/env bash
# Egress firewall for the throwaway CI job containers (the playbook .claude/skills/machine-setup/technical/
# ci-container.md, section 5.1). Root, idempotent. Runs in the Incus container fleet-ci, in its own network namespace,
# which is where the job containers' traffic is routed.
#
#   firewall.sh start|stop|status
#
# The job containers live on one docker network per slot, fleet-ci-<slot>, whose bridge is fleet-ci<slot> (created by
# the slot's supervisor). Traffic that enters from any bridge named fleet-ci+ is filtered here:
#   forwarded traffic (DOCKER-USER -> FLEET-CI-EGRESS): allow ESTABLISHED/RELATED; allow DNS (udp/tcp 53) ONLY to the
#     resolver(s) fleet-ci is configured with, read now; drop everything to 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16,
#     169.254.0.0/16, 100.64.0.0/10 (a tailnet's range), 127.0.0.0/8 and the default gateway (IPv6: fc00::/7,
#     fe80::/10, ::1, the default gateway); then RETURN, i.e. the internet is allowed.
#   traffic to fleet-ci itself (INPUT -> FLEET-CI-INPUT): allow ESTABLISHED/RELATED, drop everything else (the docker
#     bridge address, fleet-ci's own addresses and services). DOCKER-USER does not see that traffic, INPUT does.
# Jobs cannot reach each other either: each slot has its own bridge with at most one container on it, so a path from
# one job to another is routed through fleet-ci, and the other job's address is in 172.16.0.0/12.
#
# A job's DNS does not cross the egress chain: it goes through Docker's embedded resolver (127.0.0.11), which forwards
# from fleet-ci's own namespace. The DNS allow rule lets a job query fleet-ci's resolver DIRECTLY (the Incus bridge's
# dnsmasq, which the private-range and gateway drops would otherwise catch), and it stays first.
#
# The resolvers and the gateway are read when this runs: after fleet-ci's network configuration changes,
# `systemctl restart fleet-ci-firewall`.
set -euo pipefail

BRIDGE=fleet-ci+   # iptables' prefix match: every slot's bridge
EGRESS=FLEET-CI-EGRESS
INGRESS=FLEET-CI-INPUT

action=${1:-start}

# one address family: $1 = iptables | ip6tables, $2 = 4 | 6
apply() {
    local ipt=$1 fam=$2
    command -v "$ipt" > /dev/null || { echo "firewall: $ipt is not installed" >&2; return 1; }

    # the chains, emptied (idempotent), and the single jump into each
    "$ipt" -N DOCKER-USER 2> /dev/null || true        # normally docker creates it; existing before docker starts is fine
    "$ipt" -N "$EGRESS" 2> /dev/null || "$ipt" -F "$EGRESS"
    "$ipt" -N "$INGRESS" 2> /dev/null || "$ipt" -F "$INGRESS"
    "$ipt" -C DOCKER-USER -i "$BRIDGE" -j "$EGRESS" 2> /dev/null || "$ipt" -I DOCKER-USER 1 -i "$BRIDGE" -j "$EGRESS"
    "$ipt" -C INPUT -i "$BRIDGE" -j "$INGRESS" 2> /dev/null || "$ipt" -I INPUT 1 -i "$BRIDGE" -j "$INGRESS"

    # --- INPUT: nothing in fleet-ci is reachable from a job container
    "$ipt" -A "$INGRESS" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    "$ipt" -A "$INGRESS" -j DROP

    # --- forwarded
    "$ipt" -A "$EGRESS" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN

    local r
    for r in $(resolvers "$fam"); do
        "$ipt" -A "$EGRESS" -d "$r" -p udp --dport 53 -j RETURN
        "$ipt" -A "$EGRESS" -d "$r" -p tcp --dport 53 -j RETURN
    done

    local d
    if [[ "$fam" == 4 ]]; then
        for d in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 127.0.0.0/8; do
            "$ipt" -A "$EGRESS" -d "$d" -j DROP
        done
    else
        for d in fc00::/7 fe80::/10 ::1/128; do
            "$ipt" -A "$EGRESS" -d "$d" -j DROP
        done
    fi
    for d in $(gateways "$fam"); do
        "$ipt" -A "$EGRESS" -d "$d" -j DROP
    done
    "$ipt" -A "$EGRESS" -j RETURN
}

# fleet-ci's default gateway(s), $1 = 4|6
gateways() {
    local flag=-4; [[ "$1" == 6 ]] && flag=-6
    ip "$flag" route show default 2> /dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "via") print $(i + 1)}' | sort -u
}

# fleet-ci's upstream resolvers, $1 = 4|6: /etc/resolv.conf, systemd-resolved's real list, `resolvectl dns`; no loopback
resolvers() {
    {
        awk '$1 == "nameserver" {print $2}' /etc/resolv.conf /run/systemd/resolve/resolv.conf 2> /dev/null || true
        if command -v resolvectl > /dev/null; then resolvectl dns 2> /dev/null | sed 's/^[^:]*://' | tr ' ' '\n' || true; fi
    } | sed 's/%.*//' | awk -v fam="$1" '
        NF == 0 || $0 ~ /^127\./ || $0 == "::1" { next }
        fam == 4 && $0 ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/ { print }
        fam == 6 && $0 ~ /:/ { print }' | sort -u
}

remove() {
    local ipt=$1
    command -v "$ipt" > /dev/null || return 0
    while "$ipt" -D DOCKER-USER -i "$BRIDGE" -j "$EGRESS" 2> /dev/null; do :; done
    while "$ipt" -D INPUT -i "$BRIDGE" -j "$INGRESS" 2> /dev/null; do :; done
    local chain
    for chain in "$EGRESS" "$INGRESS"; do
        if "$ipt" -F "$chain" 2> /dev/null; then "$ipt" -X "$chain" 2> /dev/null || true; fi
    done
}

case "$action" in
    start)
        apply iptables 4
        # IPv6: docker gives these containers no IPv6 address (the networks are created without --ipv6); the rules are
        # there in case it ever does
        if command -v ip6tables > /dev/null; then apply ip6tables 6 || echo "firewall: ip6tables rules not installed" >&2; fi
        echo "firewall: installed ($(resolvers 4 | tr '\n' ' ')as DNS resolvers; gateway $(gateways 4 | tr '\n' ' '))"
        ;;
    stop)
        remove iptables
        remove ip6tables
        ;;
    status)
        iptables -S "$EGRESS"; iptables -S "$INGRESS"
        iptables -C DOCKER-USER -i "$BRIDGE" -j "$EGRESS" && iptables -C INPUT -i "$BRIDGE" -j "$INGRESS"
        ;;
    *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
