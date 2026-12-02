"""A stand-in for the `age` program, for tests. Run as: python fake_age.py -d -i IDENTITY | -r RECIPIENT | --version.

It is not encryption. It only has the same shape as age: `-r RECIPIENT` turns standard input into text that names the recipient,
`-d -i IDENTITY` turns that text back into the plain bytes when the identity belongs to that recipient, and fails with age's own
words when it does not. The identity's recipient is made from the identity file's text (see recipient_for).
"""
import hashlib, sys

LETTERS = "023456789acdefghjklmnpqrstuvwxyz"  # the letters an age public key may hold


def recipient_for(identity_text):
    digest = hashlib.sha512(identity_text.strip().encode("utf-8")).digest()
    return "age1" + "".join(LETTERS[b % 32] for b in digest[:58])


def main(argv):
    if argv == ["--version"]:
        print("v1.2.0-fake")
        return 0
    if len(argv) == 2 and argv[0] == "-r":
        data = sys.stdin.buffer.read()
        sys.stdout.buffer.write(("FAKEAGE1 %s %s\n" % (argv[1], data.hex())).encode("ascii"))
        return 0
    if len(argv) == 3 and argv[:2] == ["-d", "-i"]:
        try:
            with open(argv[2], encoding="utf-8") as f:
                identity = f.read()
        except OSError:
            sys.stderr.write("age: error: failed to read identity file\n")
            return 1
        parts = sys.stdin.buffer.read().decode("ascii", "replace").split()
        if len(parts) != 3 or parts[0] != "FAKEAGE1":
            sys.stderr.write("age: error: failed to read header: parsing age header: unexpected intro\n")
            return 1
        if parts[1] != recipient_for(identity):
            sys.stderr.write("age: error: no identity matched any of the recipients\n")
            return 1
        sys.stdout.buffer.write(bytes.fromhex(parts[2]))
        return 0
    sys.stderr.write("age: error: unknown arguments\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
