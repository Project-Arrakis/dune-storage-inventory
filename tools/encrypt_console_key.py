#!/usr/bin/env python3
"""Encrypt the console key to the collector's age public key, on the operator's own machine (issue 58).

  python tools/encrypt_console_key.py --key-file data/servers/<console host>/api.key --recipient age1... --out console-key.age
  python tools/encrypt_console_key.py --key-env NAME --recipient-file collector.pub --out console-key.age

The key is read the way every other tool here reads it (console_api.load_key: the folder's Windows-encrypted api.key, or the
environment variable keyEnv names) and handed to the `age` program through a pipe. The ciphertext comes back through another pipe
and is written to --out; the plain key is never written to a file, printed, or put on a command line, and nothing secret is
printed. Only the file named by --out goes to the host (the collector's PUBLIC key is the one thing needed to make it).

To swap the key later: make a new file the same way, copy it over the old one on the host, and restart the collector.
"""
import argparse, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import console_api, hosted_collector, hosted_pilot  # noqa: E402

RECIPIENT = re.compile(r"age1[023456789acdefghjklmnpqrstuvwxyz]{58}")  # the shape of an age public key (bech32)


def read_recipient(value, path):
    """The age public key from --recipient or from the first line of --recipient-file, or raise ValueError."""
    if path:
        try:
            with open(path, encoding="utf-8-sig") as f:
                value = f.read(4096).strip()
        except OSError:
            raise ValueError("the recipient file cannot be read")
    if not isinstance(value, str) or RECIPIENT.fullmatch(value.strip()) is None:
        raise ValueError("the recipient is not an age public key (it starts with age1 and is 62 characters)")
    return value.strip()


def encrypt(age, key, recipient):
    """The ciphertext of the key for this recipient, through pipes, or raise ValueError. The recipient is the only thing on the
    command line, and it is a public key."""
    try:
        done = subprocess.run(list(age) + ["-r", recipient], input=key.encode("ascii"), capture_output=True, timeout=30,
                              env=hosted_collector.child_environment())
    except (OSError, subprocess.SubprocessError):
        raise ValueError("the age program could not be run")
    if done.returncode != 0 or not done.stdout:
        raise ValueError("age could not encrypt the key for that recipient")
    return done.stdout


def main(argv=None, find=hosted_collector.find_age):
    ap = argparse.ArgumentParser(description="Encrypt the console key to the collector's age public key. Prints nothing secret.")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--key-file", help="the console key file the other tools use (api.key, Windows-encrypted)")
    source.add_argument("--key-env", help="the name of the environment variable that holds the key")
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--recipient", help="the collector's age public key (age1...)")
    who.add_argument("--recipient-file", help="a file whose first line is the collector's age public key")
    ap.add_argument("--out", required=True, help="the encrypted file to write (for example console-key.age)")
    ap.add_argument("--replace", action="store_true", help="overwrite --out when it exists")
    a = ap.parse_args(argv)
    if os.path.exists(a.out) and not a.replace:
        sys.exit("%s exists already; say --replace to overwrite it" % a.out)
    try:
        recipient = read_recipient(a.recipient, a.recipient_file)
        age = find()
        hosted_collector.check_age(age)
        key = console_api.load_key(a.key_file, a.key_env)
        cipher = encrypt(age, key, recipient)
    except (ValueError, hosted_collector.StartError, console_api.ConsoleError) as e:
        sys.exit("encrypt_console_key: %s" % e)  # none of these messages holds the key
    hosted_pilot.atomic_write(a.out, cipher)
    print("wrote %s (%d bytes). The plain key was not written anywhere. Copy only this file to the host." % (a.out, len(cipher)))


if __name__ == "__main__":
    main()
