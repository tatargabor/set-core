## ADDED Requirements

### Requirement: A call the relay recorded as ended closes its post without the grace
When the relay removes a call's waiting record because the wait ended (answered, answered at the
terminal, released, timed out, or the carrier ending for any other reason), it SHALL record the
call id as ended, with the time, in its state directory, and SHALL keep such a record for at
least one hour; the bridge SHALL ignore a record older than one day, and the relay SHALL remove
such records when it writes one, at most once an hour. A wait that goes on through another carrier is not an
end: when a hook's time runs out and the call is parked to be pulled in again, or when a
waiting record is about to be written again for the same call id, no ended record SHALL be
written. The record SHALL hold the id and the time only. The relay
SHALL NOT write such a record when it removes a waiting record it judges orphaned, and a hook
SHALL end only its own call: a waiting record another carrier wrote since is neither removed
nor recorded as ended. An ended record SHALL be dropped when a waiting record is written again
for the same call id. The bridge SHALL treat a post whose call id is recorded as ended, and has
no waiting record, as no longer waiting at once, without the two-minute grace, only when the
end is not earlier than the post's creation; the grace SHALL keep applying to a post whose
call has neither a waiting record nor such an ended record. Before it deletes a post, the
bridge SHALL read the waiting records again, not from the snapshot its poll began with, and
SHALL NOT delete a post whose call waits: such a post is open again. A post SHALL NOT be
deleted until its end is at least 20 seconds old, so that a call handed to another carrier
has its waiting record back first. When the ended records cannot be read,
the bridge SHALL behave as if there were none.

#### Scenario: Answered on the machine inside the grace
- **WHEN** a post is 20 seconds old, its call has no waiting record, and the relay recorded the call as ended
- **THEN** the poll closes the post

#### Scenario: A post whose record is not written yet
- **WHEN** a post is 20 seconds old, and its call has neither a waiting record nor an ended record
- **THEN** the poll leaves the post open

#### Scenario: A post created after the call ended
- **WHEN** a call ended, the same call id is handed over again and gets a new post, and its waiting record is missing for a moment
- **THEN** the poll leaves the new post open: the ended record is older than the post

#### Scenario: An orphaned waiting record
- **WHEN** the relay removes a waiting record whose hook it judges dead
- **THEN** no ended record is written for that call

#### Scenario: Another carrier took the session over
- **WHEN** a hook's wait ends after another carrier replaced its waiting record with a new call
- **THEN** the new call's waiting record stays, and only the first call is recorded as ended

#### Scenario: The call waits again when the poll reaches its post
- **WHEN** a poll began while a call had no waiting record and an ended record, and the call's waiting record is written again before the poll deletes the post
- **THEN** the post is not deleted and is open again

#### Scenario: A hook that ran out of time
- **WHEN** a hook's time runs out and its call is parked to be pulled in again
- **THEN** no ended record is written for the call

#### Scenario: An end that is seconds old
- **WHEN** a call's ended record is 5 seconds old when a poll notices it
- **THEN** that poll does not delete the post; a later poll does

#### Scenario: The ended records cannot be read
- **WHEN** the ended records are unreadable and a young post's call has no waiting record
- **THEN** the poll leaves the post open
