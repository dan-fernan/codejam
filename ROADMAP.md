# CodeJam Production Roadmap

The path from "runs on my laptop" to "CodeJam is live on AWS." Each milestone ends in something you can
test before you build the next one.

## Target architecture

```
                         Browser
                            │  https://<your-domain>
                            ▼
 ┌─────────────── EC2 Spot instance (us-east-2, t4g.small) ───────────────┐
 │  nginx :443  (TLS via Let's Encrypt)                                    │
 │    /       → frontend/dist (static files)                               │
 │    /api/*  → Spring :8080   (prefix stripped)                           │
 │    /ws/*   → Node   :1234   (WebSocket upgrade)                         │
 │                                                                         │
 │  Node (systemd)   ── Yjs docs in memory, write-back cache ──┐           │
 │  Spring (systemd) ◄── GET/PUT /rooms/{id}/state ────────────┘           │
 └───────┬──────────────────────────────────┬──────────────────────────────┘
         │ JDBC (TLS)                       │ lambda:InvokeFunction (IAM role)
         ▼                                  ▼
   Neon Postgres (us-east-2)      Lambda "codejam-executor" (container image, arm64)
                                    in a private subnet with no route out
```

**Principles**
- **One region:** us-east-2, next to Neon. Identity Center stays in us-east-1. It's global and only used for login.
- **One instance** runs nginx, Node and Spring. Keeping everything same-origin means no CORS and no load balancer.
- **Only Spring talks to Postgres.** Node reaches the database only through Spring.
- **Only Spring invokes the Lambda.** Users' code runs in a sandbox that has no network access and no AWS permissions.
- **All infrastructure is Terraform in `infra/`**, written by hand. No resources are created by clicking in the console.
- **Cost target:** under the $12/month budget, with an automatic stop when spending passes it.

## Status

| # | Milestone | Status |
|---|---|---|
| 0 | Account and tooling setup | ✅ Done |
| 1 | Terraform state bucket and budget | ✅ Done |
| 2 | Executor Lambda (image, ECR, function) | ⬜ Next |
| 3 | Network isolation for the Lambda (VPC) | ⬜ |
| 4 | Spring switches from Docker to Lambda | ⬜ |
| 5 | EC2 Spot instance, IAM, secrets, budget kill switch | ⬜ |
| 6 | Deploy services (nginx, systemd, build and ship) | ⬜ |
| 7 | Domain, DNS and TLS | ⬜ |
| 8 | Hardening, load test and polish | ⬜ |

---

## Milestone 0: Account and tooling ✅

- [x] AWS account on the Paid plan (upgraded automatically when Organizations was enabled), with $100 in credits
- [x] IAM Identity Center (us-east-1), with a user that has the `AdministratorAccess` permission set
- [x] AWS CLI and Terraform installed
- [x] `aws configure sso` set up the `codejam` profile (SSO region us-east-1, default region us-east-2)
- [ ] MFA on the root user, and on the Identity Center user
- [ ] (Optional) A billing support case confirming the credits survived the plan upgrade

Daily workflow: `export AWS_PROFILE=codejam` (in `~/.zshrc`), then `aws sso login` when the token expires.

## Milestone 1: State bucket and budget ✅

- [x] `infra/bootstrap/`, with local state: `codejam-tfstate-888689904745` has versioning, SSE-S3,
      the public access block, and `prevent_destroy`
- [x] `infra/main/`: an S3 backend (`codejam/terraform.tfstate`, `use_lockfile = true`)
- [x] `aws_budgets_budget.monthly`: $12/month, with email notifications
- [ ] Back up `infra/bootstrap/terraform.tfstate` outside git

## Milestone 2: Executor Lambda

Goal: a Lambda that takes `{ language, code }` and returns `{ stdout, stderr, exitCode, timedOut }`,
the same shape as Spring's current `ExecutionResult`.

### 2a. Handler and image (`backend-lambda/`)
- [ ] `Dockerfile`
  - Base image: `public.ecr.aws/lambda/python:3.12`. It includes the Lambda runtime and a local emulator.
  - Install Node 20 so one function handles both `python` and `javascript`.
  - Build for **arm64**. M-series Macs build it natively, and arm64 Lambda costs less.
- [ ] `handler.py`
  - Validate the input: a known language, and a code size cap.
  - Write the code to a fresh directory under `/tmp`.
  - Run `python3` or `node` with `subprocess.run(..., timeout=10)`.
  - Apply `setrlimit` in `preexec_fn` to limit address space (memory), number of processes, file size, and CPU seconds.
  - Truncate stdout and stderr (for example, to 64 KB each) so huge output can't blow up the response.
  - On timeout, kill the whole process group and return `timedOut: true`.
  - **Always clean `/tmp`, and leave nothing behind between invocations.** A warm container is reused
    for the next user's run.
  - Make sure the child process gets **no AWS credentials**. Pass it a minimal `env={...}`, never `os.environ`.
- [ ] Local test with the emulator:
  ```bash
  docker build --platform linux/arm64 -t codejam-executor backend-lambda
  docker run --rm -p 9000:8080 codejam-executor
  curl -s localhost:9000/2015-03-31/functions/function/invocations \
    -d '{"language":"python","code":"print(1+1)"}'
  ```
- [ ] Test cases:
  - Hello world in both languages
  - A syntax error, which should give exit 1 and stderr
  - `while True: pass`, which should time out
  - A fork bomb
  - Allocating 1 GB
  - Printing 10 MB
  - Writing a file and reading it back on the next invocation, which **must not** be found

### 2b. Terraform (`infra/main/lambda.tf`)
- [ ] `aws_ecr_repository`, plus `aws_ecr_lifecycle_policy` keeping only the last 3 images
- [ ] Push the first image by hand. The function can't be created until an image exists.
  ```bash
  aws ecr get-login-password | docker login --username AWS --password-stdin <account>.dkr.ecr.us-east-2.amazonaws.com
  docker tag codejam-executor <repo_url>:v1 && docker push <repo_url>:v1
  ```
- [ ] `aws_iam_role` for the Lambda, trusted by `lambda.amazonaws.com`, with only
      `AWSLambdaBasicExecutionRole` (logs). It gets no other permissions.
- [ ] `aws_cloudwatch_log_group` `/aws/lambda/codejam-executor`, with 7-day retention
- [ ] `aws_lambda_function`: `package_type = "Image"`, `architectures = ["arm64"]`, 256–512 MB of memory,
      and a timeout of about 15 s (above the 10 s run limit)
- [ ] Test it with `aws lambda invoke --function-name codejam-executor --payload ... out.json`

**Watch out for**
- New accounts often have an account-wide Lambda concurrency limit of **10**. Check Service Quotas → Lambda.
  That may block `reserved_concurrent_executions`. Request an increase if you need one.
- An image tag like `:latest` doesn't trigger an update when it moves. Use a new tag per build, or `image_uri` with a digest.

## Milestone 3: Network isolation (VPC)

Goal: users' code can't reach the internet, AWS APIs or your other resources.

- [ ] `aws_vpc`, plus one or two **private** `aws_subnet`s (no internet gateway, no NAT gateway, which costs about
      $32/month and isn't needed)
- [ ] `aws_security_group` for the Lambda, with **no egress rules**
- [ ] Add `vpc_config` (subnets and security group) to the Lambda. Add `AWSLambdaVPCAccessExecutionRole` to its role
      so it can create its network interfaces.
- [ ] Test: run `urllib.request.urlopen("https://example.com")` and `socket.create_connection(("1.1.1.1", 53))`
      inside the sandbox. Both must fail, while normal runs still work and logs still reach CloudWatch.

Logs still work because Lambda ships them through the Lambda service, not through your VPC.

## Milestone 4: Spring switches to Lambda

- [ ] Add the AWS SDK v2 `lambda` module to `pom.xml`
- [ ] A `LambdaRunner` with the same `run(code, language, timeout)` signature and `ExecutionResult` as `DockerRunner`:
  - Build a `LambdaClient` once, with region us-east-2 and the default credential chain
  - `invoke` with a JSON payload, then parse the response into `ExecutionResult`
  - Map `FunctionError`, throttling (429) and timeouts to clear errors, like "Execution service busy, try again"
- [ ] Choose the runner by config, for example `codejam.runner=docker|lambda`, so local dev keeps working without AWS
- [ ] Revisit `ExecutionService`'s 10-thread pool and timeout. With Lambda, the thread only waits on HTTP.
      Keep the pool at or below the Lambda concurrency limit.
- [ ] Test locally with `AWS_PROFILE=codejam` and `codejam.runner=lambda`, running real code from the Room UI

## Milestone 5: EC2 Spot instance and its permissions (`infra/main/ec2.tf`)

**Decision needed:** a persistent Spot instance with `instance_interruption_behavior = "stop"`, or an ASG of 1.
The current recommendation is **persistent Spot with stop**. It keeps a fixed instance ID, which the budget's
stop action needs, and it keeps its disk through interruptions.

- [ ] Networking:
  - A **public** subnet in the same VPC, plus `aws_internet_gateway` and a route table
  - A security group allowing inbound 80 and 443 from anywhere, and **no port 22**. Use SSM Session Manager for shell access.
- [ ] `aws_iam_role`, plus `aws_iam_instance_profile` for the instance:
  - `AmazonSSMManagedInstanceCore`, for Session Manager (shell access with no SSH keys)
  - an inline policy: `lambda:InvokeFunction` on **only** the executor's ARN
  - an inline policy: `ssm:GetParameter` on `/codejam/*`, for secrets
- [ ] Secrets go in **SSM Parameter Store**, as `SecureString` (the standard tier is free):
  `/codejam/db_url`, `/codejam/db_user`, `/codejam/db_password`. Spring reads them at startup.
  Never put them in Terraform files or user data.
- [ ] `aws_instance`, with `instance_market_options { market_type = "spot", spot_options { ... } }`:
  - `t4g.small` (arm64, 2 GB). Spring's JVM, Node and nginx all fit.
  - An Amazon Linux 2023 ARM AMI, looked up with a `data "aws_ami"` block
  - 8–16 GB gp3 root volume
  - `user_data` that installs Java 21, Node 20 and nginx
- [ ] `aws_eip`, so the public IP survives stops. Remember that every public IPv4 costs about $3.60/month.
- [ ] **The budget kill switch:** `aws_budgets_budget_action`
  - `RUN_SSM_DOCUMENTS` / `STOP_EC2_INSTANCES` on `aws_instance.app.id` at 100% actual, with `AUTOMATIC` approval
  - An execution role trusted by `budgets.amazonaws.com`, with `AWSBudgetsActionsWithAWSResourceControlAccess`
  - Stopping EC2 also stops Lambda spending, since Spring is its only caller (no function URL).
- [ ] Test: `aws ssm start-session --target <instance-id>` gets you a shell.

**Rough monthly cost (check current prices):** Spot t4g.small ~$4–5, IPv4 ~$3.60, EBS ~$1, Lambda,
ECR and S3 about $0, Route 53 $0.50. The total is about $9–11.

## Milestone 6: Deploy the services

- [ ] **Build artifacts**
  - Spring: `./mvnw package`, which produces a jar
  - Node: `npm ci && npm run build`, which produces `dist/`
  - Frontend: `npm run build`, which produces `dist/`
- [ ] **Ship them.** Start simple, with a `deploy.sh` that uploads the artifacts to an S3 path, then has the instance pull
      them using `aws ssm send-command`. GitHub Actions comes later, in Milestone 8.
- [ ] **systemd units** (`deploy/` in the repo):
  - `codejam-spring.service`: the jar with env from SSM, `Restart=always`
  - `codejam-node.service`: `After=codejam-spring.service`, with `PORT`, `SPRING_URL=http://127.0.0.1:8080`
    and `FRONTEND_ORIGIN=https://<your-domain>`. Set `TimeoutStopSec` to at least 15 s so `flushAll` finishes on SIGTERM.
  - Bind both services to `127.0.0.1` only, so nginx is the only way in.
- [ ] **nginx config:**
  - `/` serves `frontend/dist`, with an SPA fallback (`try_files $uri /index.html`)
  - `/api/` → `proxy_pass http://127.0.0.1:8080/;` (the trailing slash strips `/api`, matching Vite)
  - `/ws/` → `proxy_pass http://127.0.0.1:1234/;` with `Upgrade`, `Connection "upgrade"` and a long `proxy_read_timeout`
  - Pass `Host` through, so Node's Origin check sees the real origin
- [ ] **Spot interruptions:** AWS sends a 2-minute notice, and the OS shutdown sends SIGTERM to systemd services.
      Node's `flushAll` runs on that path. Verify it by stopping the instance mid-edit and checking that the room reloads with your edits.

## Milestone 7: Domain, DNS and TLS

- [ ] Buy a domain (about $10–15/year), from Route 53 or any registrar
- [ ] DNS: an `aws_route53_zone` (~$0.50/month) with an `A` record pointing to the Elastic IP, or use your registrar's free DNS
- [ ] TLS: **Let's Encrypt with certbot on nginx**, which is free and renews automatically. Avoid ACM with an ALB, because
      the ALB alone costs ~$16+/month.
- [ ] Redirect HTTP to HTTPS. Then `wss://` works through the same nginx.
- [ ] Update `FRONTEND_ORIGIN` and the cookie settings (`Secure`, `SameSite=Lax`) for the real domain
- [ ] Test the whole flow: create a room, open it in two browsers, edit, run code, reload, and check persistence

## Milestone 8: Hardening, load test and polish

- [ ] **Load test (local only)**, following `codejam-load-test-plan.md`: run it against localhost or the LAN,
      **never the deployed environment**, and report numbers exactly as measured. Run it with the Docker runner, and optionally
      with Spring pointed at the real Lambda to measure invocation latency.
- [ ] Rate-limit `/api/execute` per session or IP, in nginx (`limit_req`) or Spring
- [ ] CloudWatch alarm on Lambda errors and throttles. An alarm on the instance's status check is optional.
- [ ] CI/CD: GitHub Actions with **OIDC** (`aws_iam_openid_connect_provider` plus a deploy role, with no stored keys)
      that builds and pushes the Lambda image and runs the deploy
- [ ] Back up `infra/bootstrap` state. Write down how to recover from losing the instance, by recreating it with `terraform apply`.
- [ ] README: an architecture diagram, how to run locally, how to deploy, and the cost breakdown
- [ ] Later features:
  - Short room codes (rotating aliases that point at the UUID)
  - Run output shared across collaborators
  - A run timer in the UI

---

## Operating notes

- **Before every apply:** read the plan. Look for unexpected `destroy` or `must be replaced` lines.
- **When you're not using it:** stop the instance (`aws ec2 stop-instances`) to save most of the cost. The IPv4 and disk
  charges continue.
- **Never commit:** `*.tfstate`, `*.tfvars`, `.env`, secrets, or `.terraform/`. **Do commit** `.terraform.lock.hcl`.
- **Cost check:** look at Billing → Cost Explorer weekly at first, and filter by the `project = codejam` tag.
