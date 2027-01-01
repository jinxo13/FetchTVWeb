#!/bin/sh
# Sets up FetchTVWeb: checks Docker, fills in .env, starts it and looks for your box. It asks nothing, unless it cannot
# tell this computer's address. Everything else is set up on the app's Setup page.
# Run it again at any time: it keeps what is set already.
# ./setup.sh change       to choose your own password, or another address
# ./setup.sh dispatcharr  to install Dispatcharr here too, for IPTV channels (the app cannot install it)
set -e
umask 077  # what it writes holds passwords
cd "$(dirname "$0")"

steps=https://github.com/jinxo13/FetchTVWeb/blob/main/docs/guide.md

say() { printf '%s\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

# ask QUESTION: the answer is left in $answer
ask() {
    printf '%s ' "$1"
    IFS= read -r answer || stop "No answer was given, so nothing was started."
}

ask_secret() {
    hidden=$(stty -g 2>/dev/null || true)
    if [ -n "$hidden" ]; then trap 'stty "$hidden"; exit 1' INT TERM; stty -echo; fi
    ask "$1"
    if [ -n "$hidden" ]; then stty "$hidden"; trap 'exit 130' INT TERM; say; fi
}

# setting NAME: its value in .env, or nothing
setting() { sed -n "s/^$1=//p" .env | tail -n 1; }

# keep NAME VALUE: writes it to .env, in place of the line there, even one that is commented out
keep() {
    NAME=$1 VALUE=$2 awk '
        BEGIN { name = ENVIRON["NAME"]; line = name "=" ENVIRON["VALUE"] }
        index($0, name "=") == 1 || index($0, "#" name "=") == 1 { if (!done) print line; done = 1; next }
        { print }
        END { if (!done) print line }' .env > .env.new
    cat .env.new > .env
    rm -f .env.new
}

# forget NAME: takes it out of .env
forget() {
    sed "/^$1=/d" .env > .env.new
    cat .env.new > .env
    rm -f .env.new
}

random_text() { LC_ALL=C tr -dc 'a-hjkmnp-z2-9' < /dev/urandom | dd bs=1 count="$1" 2>/dev/null; }

is_home_address() {
    printf '%s\n' "$1" | grep -Eq '^(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}$'
}

# This computer's address on the home network, as far as can be told
own_address() {
    if grep -qi microsoft /proc/version 2>/dev/null; then
        return 0  # Windows (WSL): the address seen here is not the one on the home network
    elif command -v ip >/dev/null 2>&1; then
        ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1
    elif command -v ipconfig >/dev/null 2>&1; then  # a Mac
        ipconfig getifaddr "$(route -n get default 2>/dev/null | awk '/interface:/ { print $2 }')" 2>/dev/null || true
    fi
}

# ask_address: this computer's address, suggesting the one found, is left in $address
ask_address() {
    while :; do
        if [ -n "$address" ]; then ask "Address (Enter for $address):"; else ask "Address, such as 192.168.1.10 (Enter to skip):"; fi
        answer=${answer:-$address}
        if [ -z "$answer" ] || is_home_address "$answer"; then break; fi
        say "It looks like 192.168.1.10."
    done
    address=$answer
}

# free_port PORT ADDRESS TAKEN: that port, or the next one that nothing takes a connection on and that is not among TAKEN,
# those given to parts of this setup that have not started yet
free_port() {
    port=$1 on=$2
    while :; do
        case " $3 " in *" $port "*) port=$((port + 1)); continue ;; esac
        code=0
        connected=$(curl -s -o /dev/null -w '%{time_connect}' --noproxy '*' --connect-timeout 2 --max-time 2 "http://$on:$port/") || code=$?
        case $code in
            7) break ;;  # nothing there
            28) case $connected in *[1-9]*) ;; *) break ;; esac ;;  # no connection at all: an address that is not in use
        esac  # a connection taken is a port taken, whether or not anything is said on it
        port=$((port + 1))
        [ "$port" -lt $(($1 + 50)) ] || stop "No free port was found from $1 to $port at $on. Set one in .env, then run this again."

    done
    say "$port"
}

case "$*" in
    '' | change | dispatcharr) ;;
    *) stop "Run ./setup.sh to set up FetchTVWeb, ./setup.sh change for another password or address, or ./setup.sh dispatcharr to install Dispatcharr." ;;
esac

# ---- Docker ----
command -v docker >/dev/null 2>&1 || stop "Docker is needed. Install it from https://docs.docker.com/get-docker/ and run this again."
docker compose version >/dev/null 2>&1 || stop "Docker Compose is needed. See https://docs.docker.com/compose/install/"
docker info >/dev/null 2>&1 || stop "Docker does not answer. Start it, or check that you may use it (on Linux: sudo usermod -aG docker \$USER, then log in again)."
command -v curl >/dev/null 2>&1 || stop "curl is needed. Install it and run this again."
say "Docker is ready."

if other=$(docker container inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' fetchtvweb 2>/dev/null) &&
    [ "$other" != "$(pwd -P)" ] && [ "$other" != "$(pwd)" ]; then
    stop "FetchTVWeb is already installed${other:+ from $other}. Use that one, or remove it first: docker rm -f fetchtvweb"
fi

if [ ! -f .env ]; then
    cp .env.example .env
fi
chmod 600 .env  # it holds passwords

before=$(cat .env)
old_bound=$(setting BIND_ADDRESS)
old_profiles=$(setting COMPOSE_PROFILES)
# had SERVICE: whether this setup runs it already
had() { case ,$old_profiles, in *,"$1",*) return 0 ;; *) return 1 ;; esac; }
put_back() { printf '%s\n' "$before" > .env; }

# choose_password: asks for one, or makes one on Enter
choose_password() {
    say
    say "Choose a password for FetchTVWeb, 12 characters or more. Or press Enter to have one made for you."
    while :; do
        ask_secret "Password:"
        [ -n "$answer" ] || return 0
        # other characters mean something in .env
        if printf '%s' "$answer" | LC_ALL=C grep -q '[^A-Za-z0-9 _.,!@%+:/?*=~^-]'; then
            say "Use only letters, numbers, spaces and . , ! @ % + : / ? * = ~ ^ _ -"
        elif [ "${#answer}" -lt 12 ]; then
            say "That is shorter than 12 characters."
        elif [ "$answer" != "$(printf '%s' "$answer" | sed 's/^ *//; s/ *$//')" ]; then
            say "It cannot start or end with a space."
        else
            keep WEB_PASSWORD "$answer"
            return 0
        fi
    done
}

# ---- changing answers ----
own_choice=''  # an address is to be asked for, not just taken
if [ "$*" = change ]; then
    trap put_back EXIT  # unless it gets to the end of the questions
    trap 'exit 130' INT TERM
    ask "Change the password? [y/N]"
    case $answer in [Yy]*) forget WEB_PASSWORD; choose_password ;; esac
    ask "Change this computer's address? [y/N]"
    case $answer in [Yy]*) forget BIND_ADDRESS; forget HOME_NETWORK; own_choice=yes ;; esac
fi

# ---- a password, the keys and this computer's address ----
made=''
if [ -z "$(setting WEB_PASSWORD)" ]; then
    made="$(random_text 5)-$(random_text 5)-$(random_text 5)"
    keep WEB_PASSWORD "$made"
fi
[ -n "$(setting SECRET_KEY)" ] || keep SECRET_KEY "$(random_text 48)"
[ -n "$(setting SETUP_TOKEN)" ] || keep SETUP_TOKEN "$(random_text 48)"  # lets the Setup page set up the other parts

new_guide=''
address=$(own_address)
is_home_address "$address" || address=''
bound=$(setting BIND_ADDRESS)
if [ -z "$bound" ]; then
    network=$(setting HOME_NETWORK)
    # not the address found, when it is not on the network given before
    [ -z "$network" ] || [ "${address%.*}" = "${network%.*}" ] || address=''
    if [ -z "$address" ] || [ -n "$own_choice" ]; then
        say
        say "What is this computer's address on your home network? Your TV and your box use it."
        ask_address
    fi
    if [ -n "$address" ]; then
        bound=$address
        keep BIND_ADDRESS "$bound"
        [ -n "$network" ] || keep HOME_NETWORK "${bound%.*}.0/24"
        [ "$bound" = "$old_bound" ] || new_guide=yes  # its port is its own already, at the same address
    fi
fi

# ---- the parts for IPTV, which the app sets up ----
# add SERVICE: has compose run it too
add() {
    profiles=$(setting COMPOSE_PROFILES)
    case ,$profiles, in *,"$1",*) return 0 ;; esac
    keep COMPOSE_PROFILES "$profiles${profiles:+,}$1"
    new_iptv="$new_iptv $1"
}
new_iptv=''
if [ -n "$bound" ] && ! had relay; then
    relay_port=$(setting RELAY_PORT)
    if [ "$(curl -s --noproxy '*' --max-time 3 "http://$bound:${relay_port:-5007}/health" || true)" = ok ]; then
        say "A relay answers already at http://$bound:${relay_port:-5007}, so that one is used."
    else
        add relay
    fi
fi
if [ "$*" = dispatcharr ]; then
    [ -n "$bound" ] || stop "Dispatcharr needs this computer's address. Give it with ./setup.sh change, then run this again."
    say "Installing Dispatcharr: about 3 GB to download, and over 1 GB of memory to run."
    add dispatcharr
fi
trap - EXIT

# ---- start it ----
# every part that is not running has to have a port that is free, also one that was set up by a run that failed
parts='fetchtvweb:FETCHTVWEB_PORT:5002 epg-art-enhancer:EPG_PORT:5006'
case ,$(setting COMPOSE_PROFILES), in *,relay,*) parts="$parts relay:RELAY_PORT:5007" ;; esac
case ,$(setting COMPOSE_PROFILES), in *,dispatcharr,*) parts="$parts dispatcharr:DISPATCHARR_PORT:9191" ;; esac
taken=''
for each in $parts; do
    service=${each%%:*} name=${each#*:}
    name=${name%:*}
    wanted=$(setting "$name")
    wanted=${wanted:-${each##*:}}
    # one that runs is what answers on its port; not so at an address that is new to it
    if [ -n "$(docker compose ps -q "$service" 2>/dev/null)" ] && { [ -z "$new_guide" ] || [ "$service" = fetchtvweb ]; }; then
        taken="$taken $wanted"
        continue
    fi
    on=127.0.0.1
    [ "$service" = fetchtvweb ] || on=$(setting BIND_ADDRESS)
    port=$(free_port "$wanted" "${on:-127.0.0.1}" "$taken")
    taken="$taken $port"
    if [ "$port" != "$wanted" ]; then
        say "Port $wanted is in use, so $port is used instead."
        keep "$name" "$port"
    fi
done
say
say "Building and starting. The first time takes a few minutes…"
if ! ./restart.sh > setup.log 2>&1; then
    tail -n 20 setup.log >&2
    if [ "$*" != '' ]; then
        put_back
        ./restart.sh >> setup.log 2>&1 || true
        stop "It did not start, so things are as they were. All of what was said is in setup.log"
    fi
    # Docker's words for a port that something else took
    taken=$(grep -E 'port is already allocated|address already in use' setup.log | tail -n 1)
    if [ -n "$taken" ]; then
        say "A port it needs is in use: $taken"
        say "Run ./setup.sh again to have another chosen, or set that part's port in .env."
    elif [ -n "$new_guide" ]; then
        bad=$(setting BIND_ADDRESS)
        forget BIND_ADDRESS
        say "If that is about $bad, it may not be this computer's address. Run ./setup.sh change to give another."
    fi
    stop "It did not start. All of what was said is in setup.log"
fi

# asked from inside, as behind a reverse proxy it has no port of its own on this computer
tries=0
until docker compose exec -T fetchtvweb python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5001/login', timeout=3)" 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 30 ] || stop "It started, but its page does not open. See: docker compose logs fetchtvweb"
    sleep 2
done
rm -f setup.log

# ---- look for the box ----
network=$(setting HOME_NETWORK)
network=${network:-$(setting BIND_ADDRESS)}
if [ -n "$network" ]; then
    say "Looking for your box…"
    docker compose exec -T -w /www/server fetchtvweb python -m backends.discovery "$network" || true
fi

bound=$(setting BIND_ADDRESS)
address=${bound:-$address}
say
port=$(docker compose port fetchtvweb 5001 2>/dev/null | sed -n 's/.*:\([1-9][0-9]*\)$/\1/p' | head -n 1)
if [ -n "$port" ]; then
    say "FetchTVWeb is ready: http://${address:-localhost}:$port/"
else
    say "FetchTVWeb is ready, at the address your reverse proxy gives it."
fi
if [ -n "$made" ]; then
    say "Your password is: $made   (kept in .env as WEB_PASSWORD)"
else
    say "Use the password you have. Never saw it? It is WEB_PASSWORD in the file .env in this folder; ./setup.sh change sets another."
fi
say "Log in and press Connect my box: everything else is set up there."
say "Each step is also written out: $steps"
