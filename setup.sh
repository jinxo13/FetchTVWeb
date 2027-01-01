#!/bin/sh
# Sets up FetchTVWeb: checks Docker, asks a few questions, fills in .env, starts it and looks for your box.
# Run it again at any time: it keeps what is set already, and asks only for what is missing.
# ./setup.sh change asks which answers to give again.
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

# free_port PORT ADDRESS: that port, or the next one that nothing answers on
free_port() {
    port=$1 on=$2
    while :; do
        code=0
        curl -s -o /dev/null --noproxy '*' --max-time 2 "http://$on:$port/" || code=$?
        case $code in 7 | 28) break ;; esac  # nothing there, or no answer at all: an address that is not in use
        port=$((port + 1))
    done
    say "$port"
}

case "$*" in
    '' | change) ;;
    *) stop "Run ./setup.sh to set up FetchTVWeb, or ./setup.sh change to change an answer." ;;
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

# ---- changing answers: one to change is taken out, so that it is asked for below ----
# change QUESTION NAME...: asks whether to change these settings, if any is set
change() {
    question=$1 set=''
    shift
    for name in "$@"; do set=$set$(setting "$name"); done
    [ -n "$set" ] || return 0
    ask "Change $question? [y/N]"
    case $answer in [Yy]*) for name in "$@"; do forget "$name"; done ;; esac
}

before=''
old_bound=$(setting BIND_ADDRESS)
old_profiles=$(setting COMPOSE_PROFILES)
# had SERVICE: whether this setup runs it already
had() { case ,$old_profiles, in *,"$1",*) return 0 ;; *) return 1 ;; esac; }
if [ "$*" = change ]; then
    before=$(cat .env)
    put_back() { printf '%s\n' "$before" > .env; }
    trap put_back EXIT  # unless it gets to the end of the questions
    trap 'exit 130' INT TERM
    say
    change "the password" WEB_PASSWORD
    change "this computer's address, or the TV guide for Phoenix" HOME_NETWORK BIND_ADDRESS PHOENIX_GUIDE
    change "IPTV channels" COMPOSE_PROFILES IPTV_SOURCE
fi

# ---- the questions ----
made=''
if [ -z "$(setting WEB_PASSWORD)" ]; then
    say
    say "Choose a password for FetchTVWeb, 12 characters or more. Or press Enter to have one made for you."
    while :; do
        ask_secret "Password:"
        if [ -z "$answer" ]; then
            made="$(random_text 5)-$(random_text 5)-$(random_text 5)"
            answer=$made
        fi
        # other characters mean something in .env
        if printf '%s' "$answer" | LC_ALL=C grep -q '[^A-Za-z0-9 _.,!@%+:/?*=~^-]'; then
            say "Use only letters, numbers, spaces and . , ! @ % + : / ? * = ~ ^ _ -"
        elif [ "${#answer}" -lt 12 ]; then
            say "That is shorter than 12 characters."
        elif [ "$answer" != "$(printf '%s' "$answer" | sed 's/^ *//; s/ *$//')" ]; then
            say "It cannot start or end with a space."
        else
            break
        fi
    done
    keep WEB_PASSWORD "$answer"
fi
[ -n "$(setting SECRET_KEY)" ] || keep SECRET_KEY "$(random_text 48)"
[ -n "$(setting SETUP_TOKEN)" ] || keep SETUP_TOKEN "$(random_text 48)"  # lets the Setup page set up the other parts

address=$(own_address)
is_home_address "$address" || address=''
if [ -z "$(setting HOME_NETWORK)" ] && [ -z "$(setting BIND_ADDRESS)" ]; then
    say
    say "This computer's address on your home network tells FetchTVWeb where to look for your box."
    ask_address
    [ -z "$address" ] || keep HOME_NETWORK "${address%.*}.0/24"
fi

new_guide=''
if [ -z "$(setting BIND_ADDRESS)" ]; then
    say
    say "Do you have a Phoenix box, or another player, that should get a TV guide with pictures?"
    ask "A Fetch box does not need it. [y/N]"
    case $answer in
        [Yy]*)
            network=$(setting HOME_NETWORK)
            # not the address found, when it is not on the network given before
            if [ -z "$address" ] || [ "${address%.*}" != "${network%.*}" ]; then
                address=''
                say "It needs this computer's address on your home network."
                ask_address
            fi
            if [ -n "$address" ]; then 
                keep BIND_ADDRESS "$address"
                keep PHOENIX_GUIDE yes  # the Setup page starts from it
                [ "$address" = "$old_bound" ] || new_guide=yes  # its port is its own already, at the same address
            fi
            ;;
    esac
fi

# ---- IPTV channels, for a Phoenix box ----
new_iptv=''
bound=$(setting BIND_ADDRESS)
if [ -n "$bound" ] && [ -z "$(setting COMPOSE_PROFILES)" ] && [ -z "$(setting IPTV_SOURCE)" ]; then
    say
    say "Do you want IPTV (internet) channels on your Phoenix box? You can run this again later."
    say "  1) No, or not yet"
    say "  2) Yes, from my own playlist or Xtream login"
    say "  3) Yes, from the Dispatcharr I have already"
    say "  4) Yes, and install Dispatcharr here to gather them (about 3 GB to download, over 1 GB of memory)"
    while :; do
        ask "Choose 1 to 4 [1]:"
        case $answer in
            '' | 1 | [Nn]*) source='' ;;
            2) source=playlist ;;
            3) source=own-dispatcharr ;;
            4) source=dispatcharr ;;
            *) say "Type 1, 2, 3 or 4."; continue ;;
        esac
        break
    done
    if [ -n "$source" ]; then
        keep IPTV_SOURCE "$source"  # the Setup page starts from it
        profiles=''
        relay_port=$(setting RELAY_PORT)
        if had relay; then
            profiles=relay
        elif [ "$(curl -s --noproxy '*' --max-time 3 "http://$bound:${relay_port:-5007}/health" || true)" = ok ]; then
            say "A relay answers already at http://$bound:${relay_port:-5007}, so that one is used."
        else
            profiles=relay
        fi
        [ "$source" != dispatcharr ] || profiles=$profiles${profiles:+,}dispatcharr
        [ -z "$profiles" ] || { keep COMPOSE_PROFILES "$profiles"; new_iptv=$profiles; }
    fi
fi

[ -z "$before" ] || trap - EXIT

# IPTV that is no longer wanted is stopped: compose leaves running what no profile names. Its settings are kept.
for service in relay dispatcharr; do
    case ,$old_profiles, in *,$service,*) ;; *) continue ;; esac
    case ,$(setting COMPOSE_PROFILES), in *,$service,*) continue ;; esac
    docker compose --profile "$service" rm -sf "$service" >/dev/null 2>&1 || say "Stop it by hand: docker compose --profile $service rm -sf $service"
done

# ---- start it ----
to_check=''  # the ports that it does not have yet, so they have to be free
if [ -z "$(docker compose ps -q 2>/dev/null)" ]; then
    to_check='FETCHTVWEB_PORT:5002 EPG_PORT:5006'
elif [ -n "$new_guide" ]; then
    to_check='EPG_PORT:5006'
fi
# not for one that runs already: it is what answers on its port
case $new_iptv in *relay*) had relay || to_check="$to_check RELAY_PORT:5007" ;; esac
case $new_iptv in *dispatcharr*) had dispatcharr || to_check="$to_check DISPATCHARR_PORT:9191" ;; esac
if [ -n "$to_check" ]; then
    for each in $to_check; do
        name=${each%:*} wanted=$(setting "${each%:*}")
        wanted=${wanted:-${each#*:}}
        on=127.0.0.1
        [ "$name" = FETCHTVWEB_PORT ] || on=$(setting BIND_ADDRESS)
        port=$(free_port "$wanted" "${on:-127.0.0.1}")
        if [ "$port" != "$wanted" ]; then
            say "Port $wanted is in use, so $port is used instead."
            keep "$name" "$port"
        fi
    done
fi
say
say "Building and starting. The first time takes a few minutes…"
if ! ./restart.sh > setup.log 2>&1; then
    tail -n 20 setup.log >&2
    if [ -n "$before" ]; then
        put_back
        ./restart.sh >> setup.log 2>&1 || true
        stop "It did not start, so your earlier answers are back. All of what was said is in setup.log"
    fi
    if [ -n "$new_guide" ]; then
        bad=$(setting BIND_ADDRESS)
        forget BIND_ADDRESS  # so that it is asked for again
        forget PHOENIX_GUIDE
        say "If that is about $bad, it may not be this computer's address. Run this again to give another."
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
guide=$(setting PUBLIC_URL)
if [ -z "$guide" ] && [ -n "$bound" ]; then
    port=$(setting EPG_PORT)
    guide="http://$bound:${port:-5006}"
fi
[ -z "$guide" ] || say "The TV guide for your player: ${guide%/}/guide.xml (once an area is chosen on the Setup page)"
[ -z "$made" ] || say "Your password is: $made   (kept in .env as WEB_PASSWORD)"
say "Log in, then open Setup (Connect my box, or Settings > Check my setup): it leads you through the rest."
say "Each step is also written out: $steps"
say "To change an answer later: ./setup.sh change"
