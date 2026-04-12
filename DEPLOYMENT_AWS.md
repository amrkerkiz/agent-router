# AWS Deployment Guide

This repository is ready for a container-based backend deployment. The recommended public
demo stack is:

- Backend: Amazon ECR + AWS App Runner, or ECS/Fargate if App Runner is unavailable for your
  AWS account.
- Data: Amazon RDS for PostgreSQL and Amazon ElastiCache for Redis OSS.
- Frontend: AWS Amplify Hosting connected to `agent-router-frontend`.

Important: AWS says App Runner will not be open to new customers starting April 30, 2026.
Use it only if your account has App Runner access; otherwise deploy the same Docker image to
ECS/Fargate behind an Application Load Balancer.

## Backend

1. Push this backend repository to GitHub:

   ```sh
   git remote -v
   git push -u origin codex/audit-router-hardening
   ```

2. Create an ECR private repository:

   ```sh
   export AWS_REGION=us-west-2
   export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

   aws ecr create-repository \
     --repository-name agent-router \
     --region "$AWS_REGION"
   ```

3. Build and push the production image. The root `Dockerfile` downloads
   `BAAI/bge-small-en-v1.5` into the image by default so the service does not need a runtime
   model download.

   ```sh
   aws ecr get-login-password --region "$AWS_REGION" \
     | docker login --username AWS --password-stdin "$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com"

   docker build -t agent-router:prod .
   docker tag agent-router:prod "$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/agent-router:prod"
   docker push "$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/agent-router:prod"
   ```

4. Create private RDS PostgreSQL and Redis OSS resources in the same VPC. Keep the database
   private. Allow inbound PostgreSQL and Redis traffic only from the App Runner VPC connector
   security group or from your ECS service security group.

5. Store secrets in AWS Secrets Manager or SSM Parameter Store:

   ```text
   DATABASE_URL=postgresql+asyncpg://<user>:<password>@<rds-endpoint>:5432/<database>
   REDIS_URL=redis://<redis-endpoint>:6379/0
   ```

6. Create the backend service:

   - Source image: the ECR image from step 3.
   - Port: `8080`.
   - Health check: HTTP, path `/healthz`.
   - Environment variables:
     - `EMBED_PROVIDER=onnx_local`
     - `EMBED_MODEL_PATH=/opt/app/models/bge-small-en-v1.5`
     - `LOG_LEVEL=info`
     - `LOG_FORMAT=json`
     - `CORS_ALLOW_ORIGINS=https://<your-amplify-domain>`
   - Secret-backed environment variables:
     - `DATABASE_URL`
     - `REDIS_URL`
   - Networking: attach a VPC connector with private subnets if using App Runner with RDS and
     ElastiCache. If those subnets need internet access for any future runtime dependency,
     route through NAT or add the required VPC endpoints.

7. After deploy, verify:

   ```sh
   export API_URL=https://<backend-domain>
   curl -fsS "$API_URL/healthz"
   curl -fsS "$API_URL/readyz"
   curl -fsS "$API_URL/dashboard/scaling"
   ```

## Frontend

1. Push the frontend repository to GitHub:

   ```sh
   cd /Users/amrokerkiz/frontend-forge
   git remote -v
   git push -u origin codex/audit-frontend-integration
   ```

2. In Amplify Hosting, create a new app from GitHub and connect
   `amrkerkiz/agent-router-frontend`.

3. Set this build-time environment variable for the branch:

   ```text
   VITE_AGENT_ROUTER_API_URL=https://<backend-domain>
   ```

4. Use the committed `amplify.yml` build spec in the frontend repository.

5. Add an SPA rewrite in Amplify so `/scaling` and future client-side routes load `index.html`:

   ```json
   [
     {
       "source": "</^[^.]+$|\\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json)$)([^.]+$)/>",
       "target": "/index.html",
       "status": "200",
       "condition": null
     }
   ]
   ```

6. Redeploy the frontend branch, open the Amplify URL, and verify:

   - The home router can submit a prompt and display a route.
   - `/scaling` loads on refresh.
   - The browser network tab calls the backend domain successfully.

## GitHub Remotes

The intended repository mapping is:

- Backend: `git@github.com:amrkerkiz/agent-router.git`
- Frontend: `git@github.com:amrkerkiz/agent-router-frontend.git`

## Official References

- AWS App Runner availability change: <https://docs.aws.amazon.com/apprunner/latest/dg/apprunner-availability-change.html>
- App Runner VPC access: <https://docs.aws.amazon.com/apprunner/latest/dg/network-vpc.html>
- Amazon ECR registry authentication: <https://docs.aws.amazon.com/AmazonECR/latest/userguide/registry_auth.html>
- Amazon RDS DB instance creation: <https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_CreateDBInstance.html>
- Amazon ElastiCache Redis OSS serverless cache creation: <https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/GettingStarted.serverless-redis.step1.html>
- Amplify environment variables: <https://docs.aws.amazon.com/amplify/latest/userguide/environment-variables.html>
- Amplify build settings: <https://docs.aws.amazon.com/amplify/latest/userguide/deploy-nextjs-app.html>
