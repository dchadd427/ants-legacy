# The image of the CI runners (tools/private/runner_mac.sh starts it on the maintainer's Mac; docs/private/WORKFLOW_DEPLOY.md, "CI on the maintainer's Mac"): nothing is built from this file, it only
# names the image, by tag and digest like every other base image of the repository (the digest is what is pulled, the tag is for the reader and for Dependabot, which raises the pair in a pull request
# through .github/dependabot.yml; tests/scripts/test_supply_chain.py keeps the pin). The digest is the image's index, so that Docker takes the build for the Mac's own processor.
FROM myoung34/github-runner:ubuntu-noble@sha256:ac89ada3cb14b9131693f5583e9fcf3e61a4b104b20c0b885b297fc04ec08f95
