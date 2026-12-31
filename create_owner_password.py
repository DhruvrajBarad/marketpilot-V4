"""Run locally in a trusted terminal; never upload the selected password."""
from getpass import getpass
import sys
from mp_private_access import make_verifier

def main():
    if not sys.stdin.isatty():
        print("Open a trusted interactive terminal and run this script again.")
        return 1
    try:
        password=getpass("Choose an owner-only unique password (20+ characters): ")
        again=getpass("Confirm the owner password: ")
        if password != again:
            print("Passwords did not match. No verifier created.")
            return 1
        verifier=make_verifier(password)
        print("\nCopy ONLY this line into Streamlit App Settings > Secrets (preserve existing Secrets):")
        print('MP_APP_PASSWORD_HASH = "'+verifier+'"')
        print("Keep your password in your password manager. Never commit the verifier to GitHub.")
        return 0
    except (ValueError,EOFError,KeyboardInterrupt) as exc:
        print("No verifier created. Use a unique password >=20 characters, <=256 UTF-8 bytes, and matching confirmation.")
        return 1

if __name__=="__main__":
    raise SystemExit(main())
