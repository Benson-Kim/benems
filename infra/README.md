# Infrastructure

Terraform for two separate AWS accounts, and the database roles. Nothing here has been applied to a real
account. The `infrastructure` workflow checks the code without any cloud credentials.

| Folder | Run in | Creates |
| --- | --- | --- |
| `terraform/bootstrap` | each account, once | the encrypted, versioned bucket that holds Terraform state |
| `terraform/audit` | audit account | locked audit bucket, restore controls, signing key, database copies |
| `terraform/application` | application account | network, database, tasks, file buckets, load balancer, firewall, alarms, deployment roles |
| `database/roles.sql` | the database, once | the migration role and the runtime role |

The accounts are separate so that nobody who controls the application, its administrators included, can
delete the audit trail, the restore controls or the last database copies.

> **The audit bucket and the backup vault cannot be undone.** Each audit batch is locked in Compliance mode for
> seven years. The lock on the vault of database copies becomes permanent **three days** after `audit` is first
> applied: until then it can be removed, afterwards every copy stays for its full time. No person, no account
> owner and no support request can delete either or shorten a lock, and storage is paid for until it ends. Read
> the plan with a second person before applying `audit`, check the vault within the three days, and never use a
> test environment's data.

## Who may do what

| Task | Files | Outside the database |
| --- | --- | --- |
| web | writes `quarantine` and `e2ee`; reads `clean`, `exports`, `e2ee` and `evidence`; **refused writing to `clean` and `evidence`**, in its role and in the bucket policy | writes restore controls, sends email |
| documents | reads and deletes `quarantine`, `e2ee` and recordings; writes `clean`, `exports` and `evidence` | asks the malware scanner, signs safeguarding referrals with their own key |
| socket | nothing | hears live signals; exists only while `live_signals` is set |
| call-webhook | nothing | hears the media servers' notices; exists only while `media` is set, and is reachable only by them |
| call-watcher | nothing | takes people whose access ended out of calls; exists only while `media` is set |
| operations | nothing | writes restore controls, signs and stores audit batches, sends queued email |
| migrator | nothing | nothing; the only task with the table owner's connection |
| drill | nothing | reads restore controls; connects only to a restored copy |
| release | nothing | writes restore controls; the only task a person can type into, and it exists only while `account_release_task` is true |

The audit account has a separate storage key for each kind of data: audit batches, restore controls and database
copies. A role that writes restore controls can therefore not read an audit batch, whatever a bucket policy says.

Only the load balancer has public addresses, and the media servers' public side once there are [calls](#calls). Tasks
and the database have no route to the internet; they reach the cloud services they use through private endpoints.

## Trusted proxies

`TRUSTED_PROXY_COUNT` is exactly **1**. The load balancer is the only proxy, and it appends the caller's
address to `X-Forwarded-For`, so the last address is the true one and anything before it came from the caller.

- A content delivery network in front makes it 2, and the load balancer must then refuse direct traffic.
- Too high, and callers can invent an address and avoid the sign-in limits. Too low, and everyone shares one.

The load balancer forwards only the names in `host_names`. This matters: its health checks call each task by
address, so the server is told with `ALLOW_OWN_ADDRESS` to accept its own address as a host name.

## Setting up

1. Put both accounts in one AWS organization and switch on cross-account backup in its management account.
2. Enable the region in both accounts. `af-south-1` is off until someone enables it.
3. In each account run `bootstrap`, then copy `backend.hcl.example` to `backend.hcl` and fill it in.
4. Copy `terraform.tfvars.example` to `terraform.tfvars` in `audit` and `application`. Git ignores both files.
5. Apply `audit`. Put its `for_application` output in the application's `terraform.tfvars`.
6. Request the certificate, then apply `application`. Publish the `mail_dns_tokens` and ask AWS to lift the
   email sandbox. Do this before anyone is invited: a mail the provider rejects there counts as refused for good, and
   that person needs a new invitation.
7. Connect to the new database as its administrator from inside the network (for example a CloudShell session
   in the task subnets with the tasks security group) and run `database/roles.sql`. Set both passwords with
   `\password`. Confirm: `SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname LIKE 'benems%';`
8. Give each secret in `secrets_to_fill` its value in the console. None of them ever goes through Terraform.
   End the address in `database-url-migrator` with
   `?options=-c%20statement_timeout%3D900000%20-c%20idle_in_transaction_session_timeout%3D60000`. Without it the
   server asks for its own 15 seconds, which overrides the 15 minutes of the migration role and stops a long
   migration.
   Every other `database-url*` secret names `benems_runtime`. The server refuses an account that owns a table, is a
   superuser, may bypass row security, or belongs to a role that does: the web task does not start, the worker and
   the commands stop, and the log names the account in an `unsafe_database_role` event. Only `migrate` is exempt.
9. Deploy an image, run the migrator task, then create the first administrator with
   `kh_bootstrap_admin --email <address> --safeguarding`. Only someone who has safeguarding clearance can approve a
   safeguarding appointment, and the command refuses to add it once another administrator can work. That
   administrator then appoints the others in the interface. Have at least **three**: releasing a closed account takes
   two people who are not its owner. The command reads the password of a new account from
   `KH_BOOTSTRAP_ADMIN_PASSWORD` or from standard input. Everyone appointed after the first
   administrator counts as new for seven days, and cannot help to agree a safeguarding appointment in that time.

State is stored in its own bucket, encrypted with its own key, versioned, and locked while in use. It holds no
secret: the database service creates the administrator's password, and the other secrets are empty containers.

### What the image must provide

There is no image definition in the repository yet. It must:

- run as user `10001`, with a read-only root file system and a `/tmp` that user can write to
  (create it, set its owner and declare it as a volume);
- be built for `cpu_architecture`, ARM64 unless changed;
- hold the built interface and the region's database certificate bundle at `/etc/ssl/certs/database-ca.pem`;
- start in the folder that contains `manage.py`.

### Deploying

The workflow that deploys signs in with a short-lived identity token as one of two roles in the `deployment`
output. The token names the repository with its ids, and `github_repository` must match it exactly. To see it, run
`gh api repos/<owner>/<name>/actions/oidc/customization/sub` and take what follows `repo:` in `sub_claim_prefix`.

Once per repository, before the first deployment, have GitHub name the branch and the environment in the token's
subject. Without this every deployment is refused, because the roles compare the whole subject:

```sh
gh api --method PUT repos/<owner>/<name>/actions/oidc/customization/sub -F use_default=false \
  -f 'include_claim_keys[]=repo' -f 'include_claim_keys[]=ref' -f 'include_claim_keys[]=environment'
```

The subject is then `repo:<owner>@<id>/<name>@<id>:ref:refs/heads/main:environment:<environment>`. The setting covers
every workflow of the repository that asks for such a token.

Each role accepts only a job of the `main` branch in its own GitHub environment:

| Role | Environment | May |
| --- | --- | --- |
| `services_role_arn` | `github_environment` | push an image, update the web, documents and call services |
| `privileged_role_arn` | `github_privileged_environment` | change the operations, migrator and drill tasks, run migrations |

Whoever can deploy a task can run code with its rights, and the second role reaches the audit signing key and
the table owner's connection. So **protect both environments with required reviewers and allow only `main`**,
and let fewer people approve the second one. The order is:

1. Services job: push the image, tagged with its commit. `latest` is refused.
2. Privileged job: register the operations, migrator and drill tasks, run the migrator and wait for success.
3. Services job: register the web, documents and call tasks and update the services.

A server that does not name an access grant on its database connection reads nothing once the row policies ask for
one (identity migration `0013`). So for the release that brings it, and for going back past it, set
`maintenance = true` first and end maintenance only when every task runs the matching image. Requests are refused
in between, never answered with someone else's rows. Replies stored for a retry before that release are not
replayed after it.

The release that brings committees (identity migrations `0017` and `0018`, beneficiaries `0005` and `0006`) needs
maintenance in the same way. It adds columns that every new account, access grant and beneficiary must fill, and an
image from before it does not know them or the new roles. Going back past it is possible only until committees are in
use: the older rules refuse working groups and the new roles, so afterwards restore a backup instead. Going back
always drops every birth date, confirmed age and consent answer, because the older version has no place for them. In
an installation where no administrator has safeguarding clearance yet, nobody can approve the first appointment.
During that maintenance, run `kh_bootstrap_admin --email <address> --safeguarding --retire-administrators` for one
administrator. It ends the System Admin role of every other one whose account works, whom that administrator then
appoints again. Whoever is appointed again more than an hour later counts as new for seven days, as above. One whose
account is held or switched off keeps the role, so end that by hand.

From this release a graduate sees their scholarship applications only while their account is linked to their record.
Link the accounts of graduates who already have access. No page links or unlinks a beneficiary's account yet, so use
the API for both. Unlinking an account ends the access it was given as that graduate, so linking the same account
again needs that access to be given first.

Link an account straight after giving it a graduate role. Until then nothing says how old the person is, so chat
counts them as under 18 and takes them out of their conversations. A graduate role that ran out still counts until the
account is linked, which needs the role to be given again first.

Before a new adult is invited, look for a duplicate of their record and merge it. Two records that were both invited
as an adult cannot be merged with each other while both invitations or answers stand. Check the birth date with care:
once someone has answered for themselves, nobody can be made their guardian again, even if the date proves wrong.

The release that brings scholarship rules (scholarships migration `0005`) needs maintenance mode in the same way: an
older server cannot open a scholarship cycle once that migration has run.

The release that brings currency exchange (finance migrations `0006` to `0008`) needs maintenance mode in the same way:
the database then refuses money whose cost is not on record, and an older server records none. If one of these
migrations stops, it has changed nothing, so run the migrator again.

Set `image_tag` to the deployed image before the next Terraform change to a task, or the change goes back to the
old one.

### Changing secrets

Nothing rotates by itself, because each change needs a step first:

- `mfa-encryption-key`: put the new key before the old one, restart the tasks, run `kh_reseal_secrets`, then
  remove the old key.
- `outbox-encryption-key`: the same, but keep the old key while a message that failed might still be sent again.
  No two of these key lists may share a key.
- `source-key-digest-key`: put the new key before the old one and **never remove the old one**. It turns the keys
  people have in an imported register into digests, which cannot be made again with a new key. Without the old key
  an import no longer recognises anyone, and someone who was erased could be imported again. Change it while nobody
  is importing: until the last old task has stopped, that task does not recognise people a new one imported.
  The oldest one also names every legal hold, so without it a restore could not tell which holds had ended.
- `chat-franking-keys`: a list of `number:key`, each key 32 random bytes in Base64. The highest number signs. Add a
  higher number to change it and **never remove an old one**: a report about an older message is proven with it.
- `media-api-key`, `media-api-secret`: change both at a quiet hour, then replace the media servers and restart the
  tasks. Calls in progress end. Whoever knows the pair can enter or end any call, but cannot decrypt one.
- `media-state-store-password`: give the user in the state store a second password, put it in the secret, replace the
  media servers one at a time, then remove the first.
- `live-signals-url`: change it together with the broker, then restart the tasks. Meanwhile browsers ask the API.
- `secret-key`: replacing it signs everyone out, starts the counts of sign-in and mail limits again, and makes existing
  traps stop working. Plant new ones.
- `database-url*`: set the new password with `\password`, put it in the secret, then restart the tasks.

## Calls

Without `media` there are no media servers and nobody can start a call. A media server passes on sound and pictures
that the browsers have encrypted. `media_ha_enabled` chooses between one `t4g.medium` for a pilot, and a `c7g.large` in
each zone with a shared state store. A call lives on one server either way, and ends when that server stops.

Each server has two network interfaces. The private one takes orders from the application. The public one is moved into
a network namespace with the media server itself, which has no route to the private network. Its packet filter, the
subnet's rules and the server's own list of refused addresses each block the private ranges too, so a browser cannot use
the relay to reach a task or the database.

To set up:

1. Build a machine image, described below, and request a certificate for `rtc.` and `turn.` before the first of
   `host_names`.
2. For two servers, first make a user group for the Valkey engine in the cache service. Put one user in it, named
   `benems-media`, with a password of letters, digits, `-` and `_` and the access string `on ~* &* +@all -@admin`. Give
   the group's id as `state_store_user_group_id`. Terraform does not make it, because the password would be in its state.
3. Set `media` and apply. Publish the names in the `calls` output.
4. Fill `media-api-key` and `media-api-secret`, and `media-state-store-password` for two servers. Use letters, digits, `-`
   and `_` only, and at least 32 random characters for `media-api-secret`.
5. Replace the servers, which started without secrets, as described below. Then run the services job.

Calls with someone under 18 stay off until they are released separately. Turning them on is a reviewed change to this
code.

The machine image is for ARM64, with `/dev/xvda` as its root disk, and offers no way to sign in from outside. It holds:

- LiveKit server 1.14.1 at `/usr/local/bin/livekit-server`, and a system user and group named `media` to run it;
- systemd 250 or newer with `systemd-socket-proxyd`, cloud-init, `chrony`, `nftables`, `iproute`, `logrotate`, the AWS
  command line tool and the CloudWatch agent;
- nothing that configures a second network interface by itself. On Amazon Linux that is `amazon-ec2-net-utils`.

A changed template or image does not touch a running server. To replace one, wait until it has no call, then run
`aws autoscaling terminate-instance-in-auto-scaling-group --no-should-decrement-desired-capacity --instance-id <id>`. The
new one takes over its addresses. With two servers, wait until the first is healthy before replacing the second.

The server cannot limit how much one person sends, so the interface does. It accepts no codec but Opus and VP8.

`enable_governance_recording` makes the bucket, the key and the writing role for recorded board meetings. The service
that records is not part of this code. Both the bucket and the key are protected from deletion, so switching it off
again takes a deliberate change.

### When an alarm about calls sounds

- **Watch** silent for three minutes: nothing ends a pause in time, or notices that an adult left a call with a minor. Read
  the `call-watcher` log group. If a new task does not help, stop the media servers until it is found.
- **A check that failed** left one call unchecked for ten seconds. If it repeats, end that call; the log entry has the cause.
- **Traffic** over 20 GB in an hour, or worth 50 dollars in a day at `media_egress_price_per_gb`: look for calls nobody
  knows of. Set `calls_turn_audio_only = true`, apply and run the services job to switch cameras and shared screens off in every call.
  If the key may have leaked, change it.
- **Clock** over half a second off, or silent for ten minutes: tokens and notices are refused when the clocks disagree.
  Read the `media` log group, then replace the server.
- **Unhealthy**: `call-relay` affects only people behind strict firewalls, `call-signal` everyone. While `call-control` or
  `call-webhook` fails, nobody can be taken out of a call, or nobody notices that one ended.

## Scheduled work

| Command | Default | If it stops |
| --- | --- | --- |
| `kh_handle_trap_hits` | 5 minutes | an account caught by a trap whose first response failed stays open |
| `kh_ship_restore_controls` | 5 minutes | a restore could undo the newest revocations |
| `kh_send_notices` | 5 minutes | invitations, and requests to choose a new password, wait and are not mailed |
| `kh_tend_chat` | 15 minutes | people whose access ended keep their name in a conversation until someone writes there, and once the months prepared ahead are used up nobody can write at all; an open report that loses the last person able to handle it raises no alarm |
| `kh_expire_grants` | 15 minutes | ended access is still refused, but sessions are not closed |
| `kh_mission_jobs` | 15 minutes | reminders about mission trips come late, and expired operations packs keep what they held |
| `kh_ship_audit_worm` | 1 hour | audit events since the last batch exist only in the database |
| `kh_run_erasures` | 1 hour | approved erasures wait |
| `kh_purge_expired` | daily | expired records pile up |
| `kh_queue_majority_transitions` | daily | people who turn 18 are not listed for confirmation, and stay treated as children |

Every command is safe to run twice or at the same time, and picks up what an earlier run left. A run that
fails or never starts raises an alarm by email, and so does an hour in which nothing was started. Once a documents
worker runs, files that wait over ten minutes and a worker that stops reporting raise one too. Chat raises its own
alarms: when fewer than two months are prepared for messages, when a reported file or a referral is given up, and
when nobody may handle a report, because everyone who could might be involved. It keeps coming until the report is
closed or somebody can. For the last one, two custodians appoint someone from outside.

`notice-not-delivered` names one queued notice by its id and kind, never the person. `failed` means that the provider
refused it for good, or that it could not be prepared or handed over five times over about five hours, for example after
a key was removed too early. `unknown` means that no answer came, so it may have arrived; it is never sent again by
itself. The first `unknown` ends the run, so an outage costs one notice every five minutes. For an invitation, revoke it
under Access & roles and send a new one. For a new password, tell the person to use "Forgotten your password?" on the
sign-in page. A run that is stopped in the middle of a mail leaves that notice `unknown` too, and only the alarm for a
failed task says so. A notice about a new password that has waited for a day is closed without being sent, and nobody is
told; the same link on the sign-in page still helps the person. After a restore, an invitation that went out in the
hours that were lost can go out once more, with the same link.

Failed migrations, drills, documents workers and release tasks raise the same alarm. Stopping a documents or
release task ends it with code 143, which is expected; 137 means it was killed or ran out of memory. Two alarms
watch database connections: the first at 45 leaves time to act, and a full deployment can set it off. The second, at 57,
means that something is wrong, since the server role is refused more than 60.

At most this many are open, with two web tasks, one documents worker and two media servers. A scheduled command
takes one more while it runs.

| Task | Each | Normally | During a deployment |
| --- | --- | --- | --- |
| web | 8 | 16 | 24 |
| socket | 10 | 10 | 10 |
| call-webhook | 4 | 8 | 12 |
| call-watcher | 2 | 2 | 4 |
| documents | 1 | 1 | 2 |
| **Together** | | **37** | **52** |

With a third web task a deployment would leave none to spare. Raise it in `infra/database/roles.sql` first.

To run a command by hand, start the operations task with a command override. Overrides, and anything a command
prints, are recorded in the account's logs, so never pass a secret that stays valid.

## Runbooks

### Restore the database

1. Set `maintenance = true` and apply `application`. It stops the web and worker services and the schedules, and
   keeps them stopped through the other changes below. The media servers stop too, and with them every call. The
   alarms for silent schedules, for the file queue, for the watch over calls and for the media servers' clocks are
   expected meanwhile.
2. Restore to a new instance: to a moment in time, or from the copy in the audit account, which first has to
   [come back](#bring-a-copy-back-from-the-audit-account).
3. Put the new address in the `database-url` secret.
4. Run the operations task with `kh_restore_drill --confirm-database benems --confirm-host <new address>`. It
   closes every account, brings back the controls made after the backup and applies them. If it fails, fix the
   cause and run it again with the `--resume <id>` it printed. If it warns that the store lacks controls this
   backup has, copying had stopped before the backup: compare who has access with your own records first. A copy
   that stopped later cannot be noticed, so check when `kh_ship_restore_controls` last succeeded either way.
5. Run `kh_ship_audit_worm --after-restore` once. It starts a new audit chain that names where the old one ended.
6. Release the first administrators at a terminal, all together, as described below. An account that was already
   closed for a trap is not released by accident: the request is refused until someone confirms that they looked
   into it.
7. Set `maintenance = false` and apply. Administrators then release everyone else in the application. Those
   people set a new password through an emailed link, so email must work first.
8. See to encrypted chat. Devices that were removed after the backup count again, and so do people who were taken out
   of a conversation. Nobody can repeat that for them while accounts are closed: only its owner can remove a device,
   and only a manager in the conversation can take somebody out.
   - Before step 7, list what has to be repeated. The restored database does not have these entries. Look in the
     batches in the audit account for `chat_device.revoke`, `chat_room.remove_person`, `chat_room.leave` and
     `chat_room.access_ended` later than the backup.
   - Release those who removed a lost or stolen device one at a time, while you speak to them, and have them remove
     it at once. Until they do, whoever has that device may be let into their conversations again.
   - Release the managers of the listed conversations before the people who had been taken out, and have them take
     those people out again first.
   - Tell everyone by phone or in person that the server was put back. A browser that saw a device come or go after
     the backup warns of two lists of device keys. Its owner presses "Read the list again" only after hearing why.
   - A browser that was added after the backup says it was removed. Its owner clears it and adds it again.
   - Conversations go on by themselves, with a mark at the place. What was written after the backup stays only in
     browsers that had read it. It can still be reported, but not proven.

### Bring a copy back from the audit account

Needed when the application account has lost its own backups. A copy cannot be restored from another account.

1. In `audit`, set `return_copies_to_application = true` and apply. Until then the application account cannot read
   a copy, even one that is sent to it. If that account itself is lost, set up a new one first and put its id in
   `application_account_id`.
2. In the audit account, start a copy job for the newest good recovery point, to the vault
   `benems-<environment>-database` of the application account. It needs a role in the audit account that the backup
   service can use. Terraform does not create one; the service offers to create its default role.
3. In the application account, restore the copy from that vault to a new instance and go on with the restore.
4. Set `return_copies_to_application = false` and apply again.

This has not been tried in a real account. Do it once in the first rehearsal, and note how long the copy takes.

### Release an account at a terminal

Needed only when fewer than two administrators can sign in. Each account is released by two custodians who are
different people and not its owner. Each types their own password and an authenticator or recovery code, which are
not shown or logged. A passkey cannot be used at a terminal, and administrators sign in with passkeys, so **every
administrator must keep their recovery codes outside the system**. A restore brings back the codes that were valid
when the backup was made; make new ones afterwards.

Bring **three** administrators and release all three at once: a released person whose password is retired could
not take part in the next release.

1. Set `account_release_task = true` and apply `application`. This opens the private endpoint for terminals.
2. Start the `release` task with `aws ecs run-task --enable-execute-command` in the task subnets and the tasks
   security group. It ends by itself after an hour.
3. Connect with `aws ecs execute-command --interactive --container app --command "python manage.py
   kh_release_account --reason <text> ..."`, with `--custodian <email>` for each person present and
   `--account <email>` for each account to open. A custodian whose own account is opened chooses a new password
   on the spot. Either every account opens or none does. Add `--after-review` for one that a trap closed.
4. Stop the task, set `account_release_task = false` and apply again.

Anyone allowed to call `ecs:ExecuteCommand` can type into this task, so give that permission to the custodians
only. This path has not been tried in a real account: try it in the first rehearsal.

A custodian must have held an administrator role for seven days. Extending a role does not restart that time.
When no two such people are left, or in the first week of a new installation, use the last resort below.

If no administrator can sign in at all, `kh_bootstrap_admin --email <address>` creates one. It is the last
resort, it is written to the audit trail, and two people should be present. Use a password that is changed at
once, because the override that carries it is logged. It refuses while anyone still holds the System Admin role
in an open account. When none of them can sign in any more, add `--retire-administrators`, which ends their role.

### Rehearse a restore

Every three months, and before the first real use: restore to a separate instance, put its address in the
`database-url-drill` secret, and run the **drill** task with `kh_restore_drill --confirm-database benems
--confirm-host <address of the copy>`. The copy has the same database name as the real one, so check the address.
This task can read the restore controls but can write to nothing except that copy. Record how long it took, then
delete the instance.

### Someone read a trap record

A trap is an identifier that no list, search or report ever shows, so asking for it means someone is trying
identifiers or copying records. The person's sessions end, the account is closed, and an alarm is sent. The
caller sees only an ordinary "not found".

1. Find the audit events `detection.trap_triggered` or `detection.trap_linked`. The second means the request
   looked like a followed link, which can happen to someone innocent but which a program can imitate. The
   session ended and the account stays open; reading on takes a new identity check. Asking for a second trap, or
   for the same one in a new session, within 30 days closes the account. The alarm is sent even when the
   account was closed already.
2. Speak to the person by phone, not email. Look at what they read in the hours before.
3. If it was a mistake, two custodians release the account under account releases and confirm the review. Its
   authenticators are removed, so its holder enrols again.
4. Retire a trap that may have become known with `kh_retire_trap --trap <record id>`, and plant a new one. The
   record id is in the alert.

Only asking for a record counts: an identifier in the address, or in an `id` field. One that someone pasted
into a reason or an imported file does nothing.

Plant a trap with `kh_plant_trap --placement "<where>"`. The identifier is printed once and is kept only as a
keyed digest, so nobody can look it up later. It also lands in the operations log group: limit who can read
that, and delete the log stream afterwards. The digest depends on the server's secret key, so **plant new traps
after changing that key**.

### Check the audit trail

Copy the bucket's `audit/v1/` folder and the public half of the signing key to a computer that is not
connected to either account, and run `kh_worm_verify <folder> --public-key <file>`. It proves that no event in
the copied batches is missing, changed or out of order. It cannot know about newer batches that were left out of
the copy: add `--expect-head <hash of the newest event>` to prove the copy is complete.

After a restore the trail continues in a new lineage, and the end of the old one is no longer covered by the
newest event. `lineage_heads` in the report names the last event of each lineage. Keep each report outside both
accounts, and give the last value you have for an old lineage as another `--expect-head`. `restarts_to_explain` lists
restores after which no older batch was found: that is right only if nothing was shipped between the backup and
the restore.

## Limits to know

- The firewall refuses requests that look like an attack, from known bad addresses, and from hosting companies.
  VPN services are only counted, because staff may use one, and the same rule covers Tor and other anonymous
  proxies. Large bodies are also only counted: an import
  row can hold 64 KB. Uploaded files and imported rows are let through even when their contents look like an
  attack, because documents and free text do. The server checks both itself.
- `requests_per_address` counts a whole school or office that shares one address. Without live signals each open
  conversation asks about 30 to 60 times in five minutes. Raise it if the
  `requests-per-address` metric shows honest offices being blocked.
- The documents worker is described but runs zero copies until `process_files` is in the image. Uploads also need
  a malware scanner in this network that works without internet access; choosing and running one is not decided.
  Until `malware_scanner` names it, every upload is refused. For ClamAV set `AlertExceedsMax yes`, and
  `StreamMaxLength`, `MaxScanSize` and `MaxFileSize` to at least 25 MB, or it passes files it did not scan.
- An erased file is out of the application's reach within an hour, but its bucket keeps the deleted copy for 30 days
  (`clean`), seven days (`e2ee`, `evidence`) or one day (`quarantine`, `exports`) so that a mistake can be undone. Say so when promising an erasure,
  or lower `previous_versions_days` in `storage.tf`.
- A legal hold brings back a file that was removed up to a day before, from the deleted copy. So never set
  `previous_versions_days` to 0.
- Once a graduate's award has started, the encrypted conversations about that graduate, with their files and titles,
  are kept with the award's records: until seven years after the financial year the award ends in, instead of three
  years from the day each message was sent. They are not removed by themselves then either, but once somebody has
  released that hold and no other hold keeps them.
- An erasure that waits for a legal hold gives the same reason whatever the hold is for, and only people cleared for
  safeguarding see a safeguarding hold in the list. Someone who sees an erasure wait and no hold listed can still
  guess why.
- Erasing an applicant leaves the outcome, the total score, the number of criteria judged on a verified fact and the
  decision of a scholarship case for the award record. The total and that number can hint at an answer when the rules
  have few criteria, or when the total is 0 or 100%.
- Encrypted chat works without a broker of live signals: browsers then ask the API every few seconds. To open sockets,
  run a broker that speaks the Valkey protocol in this network, with encryption in transit and a password, and set
  `live_signals`. It carries ids and no content. One socket task uses up to 10 of the 60 database connections.
- Chat needs no documents worker to send and read messages and files. It does need one, and a scanner, to check
  reported files and to prepare referrals, and one to clear the storage of files nobody sent and of files whose
  messages are past their time. Two custodians can hand over a case without waiting for the scanner; the archive then
  keeps the unchecked files apart.
- Files in `e2ee` are encrypted by the sender, so the malware scanner cannot check them; the recipient's browser does.
  A reported file is decrypted in the documents worker's memory, scanned there and kept in `evidence` under its own key.
- Calls are at `rtc.` before the first of `host_names`; the content policy allows no other place, and `RTC_HOST` tells
  the server. Whatever serves the interface must send the same security headers as
  the server, which `ui/vite.config.ts` lists, and open the camera and microphone only on `/calls/` pages.
- The load balancer's log keeps the address of each request to join a call, with the short-lived token in it. Treat the
  log bucket as private, and keep those tokens short.
- The firewall blocks a request whose query string is over 2 KB, and browsers join a call with such a string. If joining
  fails with a 403, look for `SizeRestrictions_QUERYSTRING` in the firewall log.
- Backups in the audit account are kept 35 days, and restore controls 400 days. Keep the second the longer.

## Differences in `af-south-1`

- It is an opt-in region. Sign in through the regional token service; tokens from the global one are refused.
- Email leaves through the API only, because AWS does not offer SMTP there. The roles of the web and operations tasks
  are what allow it, so there is no mail password.
- Not confirmed in AWS's documentation, so prove each in the first rehearsal: that the backup service names this
  account (`aws:SourceAccount`) when it takes its role and sends an alert; which service (`kms:ViaService`) uses the
  database key for a copy to the audit account; and which of the two backup roles puts it into the vault. Each rule
  is the strict one, so a wrong guess shows as a failed copy or a missing alert, never as open access.
- Also not confirmed, so check before the first apply: the private endpoint for the email
  API, cross-account copies of database backups, and malware scanning of stored files.
- For calls, also not confirmed: that the region offers `c7g.large` and `cache.t4g.micro`, that a new media server can
  take over the interfaces of the one before it without help, that relayed traffic from a server to its own public
  address arrives, and the price of traffic behind the 50 dollar alarm.
- Load balancer logs can only be encrypted with the storage service's own keys, so the log buckets use those.

## Monthly cost

List prices for `af-south-1` read from the AWS price files on 23 December 2026, in US dollars before tax, for
730 hours. This is an estimate, not a quote.

| Item | Assumption | Cost |
| --- | --- | --- |
| Database | `db.t4g.small` with a standby, 20 GB | 66 |
| Private endpoints | 6 services in one zone | 57 |
| Web tasks | 2 at 0.5 processor and 1 GB, ARM64 | 39 |
| Load balancer | light traffic, 2 public addresses | 31 |
| Logs, metrics, alarms | about 5 GB of logs | 12 |
| Firewall | 8 rules, 1 million requests | 14 |
| Encryption keys | 9 | 9 |
| Scheduled tasks | about 1,200 one-minute runs a day | 8 |
| Files and database copies | about 20 GB of files, 30 GB of copies | 5 |
| Secrets | 9 | 4 |
| **Total** | | **about 244** |

Calls are not in this table: a media server, two more load balancers, two small tasks and above all the traffic to the
internet, which has alarms of its own. Work it out before setting `media`. A running documents worker adds about 23. To spend less: `database_multi_az = false` saves about 33, but an outage of
one zone then means restoring; one web task instead of two saves about 19, but each failure is a short outage.
Do not save on the audit account. It costs under 10. AWS also has credits for non-profits, which are worth
applying for.

## Checks

The workflow runs these with pinned versions. The tests use a stand-in for the cloud provider.

```
terraform fmt -check -recursive
terraform -chdir=<root> init -backend=false && terraform -chdir=<root> validate
terraform -chdir=<root> test
tflint --recursive --config "$PWD/.tflint.hcl"
checkov --directory . --config-file .checkov.yaml
```
