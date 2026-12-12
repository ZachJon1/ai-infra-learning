# Day 75 - Object Storage for AI Infrastructure (Amazon S3)

**Roadmap:** Day 75/220 | **Region:** `us-east-2` | **Workload:** model artifact repository for GPU inference

## Goal
Use object storage to publish and retrieve model metadata, understand secure and versioned artifact delivery, and design a reliable S3-to-GPU model-loading process. The lab uses a small JSON manifest rather than costly model-weight uploads.

## Architecture

```text
                        PRIVATE S3 BUCKET
                 models/qwen/<release>/files
                  manifest + trusted checksum
                               |
                   authenticated GetObject
                               |
                 -----------------------------
                 |             |             |
              GPU pod A     GPU pod B     GPU pod C
              local cache   local cache   local cache
                 |             |             |
           verify + load  verify + load  verify + load
                 |             |             |
           readiness OK only after model serves requests
```

## Commands (annotated)

> Set `BUCKET` to a bucket **you own**. AWS may charge for storage and requests. Never commit secrets, access tokens, or AWS account identifiers.

```bash
aws --version
# aws = AWS CLI; --version = installed CLI version.

aws sts get-caller-identity
# sts = Security Token Service; get-caller-identity = current principal.

BUCKET="ai-infra-artifacts-your-unique-suffix"
# Assign your bucket name to a shell variable.

aws s3 ls "s3://$BUCKET/"
# s3 = high-level S3 commands; ls = list contents.

printf '{"model":"Qwen2.5-0.5B","version":"v1"}\n' > model-manifest.json
# printf = write text; > = redirect to a local file.

aws s3 cp model-manifest.json "s3://$BUCKET/models/qwen/v1/model-manifest.json"
# cp = copy local file to S3; target URI contains the object key.

aws s3api head-object --bucket "$BUCKET" --key "models/qwen/v1/model-manifest.json"
# s3api = low-level API; head-object = metadata without object body.

aws s3 cp "s3://$BUCKET/models/qwen/v1/model-manifest.json" downloaded-manifest.json
# Reversed cp paths download the object locally.

mkdir -p ~/models/qwen/v1
# mkdir = make directory; -p = create missing parent directories.

cp ~/model-manifest.json ~/models/qwen/v1/
# cp = copy the existing manifest into the local model tree.

aws s3 sync ~/models/ "s3://$BUCKET/models/" --dryrun
# sync = compare and copy changes; --dryrun = preview only.

aws s3 sync ~/models/ "s3://$BUCKET/models/"
# Remove --dryrun to perform transfers after inspecting the preview.
```

**Alternatives:** `aws s3 ls ... --recursive` lists all nested prefixes; `aws s3 sync s3://... ./local/` downloads a prefix; `aws s3api list-object-versions` examines version history. Avoid `sync --delete` unless destination deletion is intentional.

## Security and recovery

- Use a **private bucket** and narrowly scoped role permissions (`s3:GetObject` for current versions; `s3:GetObjectVersion` when explicitly reading historical versions).
- SSE-S3 encrypts at rest by default; SSE-KMS can require `kms:Decrypt` and additional KMS key policy authorization.
- Prefer immutable model release identifiers and checksum verification before model loading.
- **Important:** An unqualified delete in a versioning-enabled bucket inserts a *delete marker*. It does not promote a previous version. Recover via a verified historical version or a deliberate copy to a new current version.
- Deep Archive requires restoration before reading; it is not an appropriate dependency for immediate model startup.

## Observed lab results

From the terminal output provided during the session:

| Experiment | Observed outcome |
|---|---|
| AWS CLI and identity | Worked; role-based session |
| Create S3 bucket in `us-east-2` | Succeeded |
| Upload manifest, list objects, `head-object` | Succeeded |
| Object encryption metadata | `AES256` (SSE-S3) |
| Download manifest | Succeeded |
| `sync ./models/ ... --dryrun` | Failed because the **local** `./models/` directory did not exist |
| Local directory fix, sync retry, versioning exercise | **Not yet confirmed in shared output** |

## Troubleshooting playbook

1. **403 AccessDenied:** confirm the exact pod identity, IAM/bucket restrictions, potential explicit denies, S3 version permissions, and SSE-KMS decryption access. Missing keys can sometimes produce 403 without `s3:ListBucket`.
2. **404 NoSuchKey:** verify the complete key, release prefix, and current delete marker.
3. **Slow cold start:** separate time spent downloading, validating, model loading, and awaiting readiness. Measure cache-hit rate and network throughput; prewarm and stagger restarts if needed.
4. **Wrong model:** validate release identifier, checksums, version-aware cache key, and rollout configuration.

## Official references

- [S3 Versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html)
- [Deleting S3 objects](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeletingObjects.html)
- [S3 403 troubleshooting](https://docs.aws.amazon.com/AmazonS3/latest/userguide/troubleshoot-403-errors.html)
- [S3 storage classes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-class-intro.html)
- [S3 performance guidelines](https://docs.aws.amazon.com/AmazonS3/latest/userguide/optimizing-performance-guidelines.html)
