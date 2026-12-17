# Working on Meteor

Read [CONTRIBUTING.md](CONTRIBUTING.md) for the current environment, commands and verification workflow. The [operator guide](docs/operations.md) covers local station data, the radio and service configuration. Use an isolated configuration for tests. The automated suite requires no antenna or live CelesTrak request.

For the existing Raspberry Pi deployment, preserve the operator's existing meshtastic virtual environment and private configuration. Verify Python and binary compatibility before upgrading it. Build the frontend on a development machine when resources are limited. The sample systemd unit assumes a dedicated installation, so adapt its executable, service account and paths to the actual deployment.
