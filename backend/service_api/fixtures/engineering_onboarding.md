# Engineering Onboarding Handbook

## Metadata

- Service: `engineering-platform`
- Document type: `handbook`
- Version: `1.2`

## Access and local development

Complete identity verification, enable multi-factor authentication and request only required development resources. Production access is not part of the default role. Use the approved runtime, copy the environment template and store secrets in the team secret manager. Never commit local environment files or service tokens.

## Change and incident workflow

Create a short-lived branch, link the change to a tracked requirement, request owner review and merge after required checks pass. Operational changes need rollback and observable validation steps. New engineers may observe incidents; only the incident commander authorizes production changes. Timeline entries use request IDs and sanitized evidence.

