## ADDED Requirements

### Requirement: A call the relay recorded as ended closes its post without the grace
When the relay removes a call's waiting record because the wait ended (answered, answered at the
terminal, released, timed out, or the carrier ending for any other reason), it SHALL record the
call id as ended, with the time, in its state directory, and SHALL keep such a record for at
least one hour and at most one day. The record SHALL hold the id and the time only. The bridge
SHALL treat a post whose call id is recorded as ended, and has no waiting record, as no longer
waiting at once, without the two-minute grace; the grace SHALL keep applying to a post whose
call has neither a waiting record nor an ended record. When the ended records cannot be read,
the bridge SHALL behave as if there were none.

#### Scenario: Answered on the machine inside the grace
- **WHEN** a post is 20 seconds old, its call has no waiting record, and the relay recorded the call as ended
- **THEN** the poll closes the post

#### Scenario: A post whose record is not written yet
- **WHEN** a post is 20 seconds old, and its call has neither a waiting record nor an ended record
- **THEN** the poll leaves the post open

#### Scenario: The ended records cannot be read
- **WHEN** the ended records are unreadable and a young post's call has no waiting record
- **THEN** the poll leaves the post open
