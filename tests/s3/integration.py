#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["moto[iam,s3,server,sts]==5.2.7"]
# ///
"""Run the S3 store against a local S3 server that checks signatures, with credentials from every supported place."""

import json
import logging
import pathlib
import subprocess
import tempfile
import urllib.request

import boto3
from moto.server import ThreadedMotoServer

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROGRAM = ROOT / "build/s3-integration"
WRITTEN = ["dir/a b+c.txt", "dir/x=1/y.txt", "dir/x=1/é.txt", "large.bin", "one.txt"]
ALLOW_S3 = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "s3:*", "Resource": "*"}]})
NEVER = 1_000_000


def run(env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run([PROGRAM], env=env, capture_output=True, text=True, timeout=120)


def main() -> None:
    subprocess.run(["blood", "build", "plasma.tests.s3.main", "-o", PROGRAM], cwd=ROOT, check=True)
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    host, port = server.get_host_and_port()
    url = f"http://{host}:{port}"

    def check_signatures_after(requests: int) -> None:
        body, headers = str(requests).encode(), {"Content-Type": "text/plain"}
        urllib.request.urlopen(urllib.request.Request(f"{url}/moto-api/reset-auth", body, headers)).close()

    root = {"endpoint_url": url, "region_name": "eu-west-1", "aws_access_key_id": "root", "aws_secret_access_key": "root"}
    s3, iam = boto3.client("s3", **root), boto3.client("iam", **root)
    try:
        with tempfile.TemporaryDirectory() as home:
            aws = pathlib.Path(home, ".aws")
            aws.mkdir()
            token = pathlib.Path(home, "token")
            token.write_text("header.payload.signature\n")
            iam.create_user(UserName="plasma")
            iam.put_user_policy(UserName="plasma", PolicyName="s3", PolicyDocument=ALLOW_S3)
            key = iam.create_access_key(UserName="plasma")["AccessKey"]
            role = iam.create_role(RoleName="plasma", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
            iam.put_role_policy(RoleName="plasma", PolicyName="s3", PolicyDocument=ALLOW_S3)
            (aws / "credentials").write_text(
                f"[work]\naws_access_key_id = {key['AccessKeyId']}\naws_secret_access_key = {key['SecretAccessKey']}\n"
            )
            base = {"HOME": home, "AWS_REGION": "eu-west-1", "AWS_ENDPOINT_URL": url, "AWS_EC2_METADATA_DISABLED": "true"}
            keys = {"AWS_ACCESS_KEY_ID": key["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": key["SecretAccessKey"]}
            identity = {"AWS_ROLE_ARN": role, "AWS_WEB_IDENTITY_TOKEN_FILE": str(token)}
            metadata = {"AWS_EC2_METADATA_DISABLED": "false", "AWS_EC2_METADATA_SERVICE_ENDPOINT": url}
            # The server gives out metadata credentials that belong to no user, so it cannot check their signatures.
            # STS takes requests without a signature, which the server does not know, so it skips that first one.
            cases = {
                "environment": (keys, 0, f"{key['AccessKeyId']} permanent"),
                "profile": ({"AWS_PROFILE": "work"}, 0, f"{key['AccessKeyId']} permanent"),
                "web-identity": (identity, 1, "ASIA"),
                "metadata": (metadata, NEVER, "test-key temporary"),
            }
            for name, (extra, unchecked, expected) in cases.items():
                s3.create_bucket(Bucket=name, CreateBucketConfiguration={"LocationConstraint": "eu-west-1"})
                check_signatures_after(unchecked)
                result = run({**base, **extra, "AWS_S3_BUCKET": name, "AWS_S3_PREFIX": "lake"})
                check_signatures_after(NEVER)
                assert result.returncode == 0, f"{name}: {result.stderr}"
                assert result.stdout.startswith(expected), f"{name}: found {result.stdout!r}, not {expected!r}"
                stored = [o["Key"] for o in s3.list_objects_v2(Bucket=name)["Contents"]]
                assert stored == [f"lake/{key}" for key in WRITTEN], f"{name}: the bucket has {stored}"
                assert not s3.list_multipart_uploads(Bucket=name).get("Uploads"), f"{name}: an upload is left behind"
                print(f"{name}: passed")

            check_signatures_after(0)
            result = run({**base, **keys, "AWS_SECRET_ACCESS_KEY": "wrong", "AWS_S3_BUCKET": "environment"})
            assert result.returncode == 1 and "permission denied" in result.stderr, f"a wrong key: {result}"
            print("a wrong key is refused: passed")
    finally:
        server.stop()


if __name__ == "__main__":
    main()
