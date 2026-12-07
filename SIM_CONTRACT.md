# Flight lab contract · draft for review

Sprint 0 planning only. Python authority, one local ship and the keyboard-first Godot cockpit are established direction. All numeric settings, protocol and fixture choices below are proposals. No implementation or performance result is implied.

## Coordinates and motion

Use SI seconds, metres, kg, N, radians and binary64 in Python. World is inertial. Body axes are forward +X, left +Y, up +Z, right-handed and coincident at reset. Use active body-to-world Hamilton unit quaternions in [w,x,y,z] order. Godot maps both bases by C(x,y,z) = (−y,z,−x). Apply C to vectors and C R Cᵀ to orientation, equivalently Godot Quaternion(−y,z,−x,w) for the quaternion components. Convert once on receipt. Use shortest-arc interpolation, never Euler interpolation.

Require native round trips for all three basis vectors, identity and ±90° about each axis. Identity forward maps to Godot −Z. Positive quarter yaw maps forward to world +Y and Godot −X. Check orthogonality, determinant +1 and q/−q equivalence. Compare unit vectors within 1e−5 per component in Godot. These are expected values awaiting a native test.

For target minus ship displacement r and velocity u, range = |r|, speed = |u| and closing = −dot(r,u)/|r|. At zero range show closing as unavailable and still test speed. A transverse pass can have zero closing and high speed.

## Boundary n advances state n−1 to n

1. Schedule with a monotonic accumulator, fixed dt = 1/60 s, tick zero at reset. Never vary dt or skip simulation ticks to match rendering. Log backlog. If behind by 250 ms, revoke live control before catch-up and require a new claim. Process disconnects and epoch changes before input.
2. Resolve ownership, sequence, validity, cutoff and expiry per [pilot rules](INPUT_AND_ASSIST.md). Record all dispositions and live safety events at their effective tick. Use only recorded events and ticks during replay.
3. Derive body angular rate by multiplying the dimensionless body rate vector (length limited to one) by π/6 rad/s. This is direct rate control. No angular momentum model yet. Rotate body forces with start-of-step orientation. Compute constant world acceleration a = R(q) F / mass. Use p′ = p + v dt + a dt²/2, v′ = v + a dt. Right-multiply q by the axis-angle increment about body rate through |ω|dt and normalize. Zero rate uses identity.
4. Debit delivered effort once, evaluate finish, increment revision once and emit acknowledgements and state for n. Reads are pure. Keep every tick for comparison. Publish every third tick (20 Hz), plus immediate safety or authority changes. A repeated publication carries the same revision.

## Limited output and endurance

Fixture mass stays 1,000 kg. Main drive maximum 1,000 N along body +X. Available fraction = min(scenario ceiling, remaining drive seconds / dt). Delivered fraction = min(request, available) when armed, otherwise zero. Report all fractions against rated maximum. A 0.30 ceiling and 0.60 request yield 300 N. RCS translation is independent, 100 N times a body vector limited to unit length. No free translation while cut.

Proposed fixture abstraction for Flax to review: start with 120 full-drive seconds and 60 full-RCS seconds. Limit RCS magnitude by remaining RCS seconds / dt before integration. Debit each reserve by its delivered fraction or vector norm times dt, floor at zero. A half-tick reserve permits half output for one tick then none. Rotation is kinematic and costs neither reserve. No simulated fuel mass, reactor or heat model. Flag unavailable systems as unmodelled. Reject this abstraction if the game needs changing acceleration as tanks empty. Flax decides before implementation after reviewing the partial-tick, cap and coast examples.

## Local wire v1

Proposed Python package `flight_lab` and Godot project `cockpit/`. One TCP endpoint on 127.0.0.1 with OS-assigned port passed by launcher. UTF-8 newline-delimited JSON objects, maximum 16 KiB per line. Reject non-finite numbers, duplicate keys, invalid types, unknown fields and unsupported versions. Close on framing errors. Bound queues and drop superseded unsent poses only. Disconnect a stalled reader rather than block Python or discard acknowledgements.

- Server hello carries v, type, epoch, session, tick, revision, role, fixture and seed. Send a full snapshot on entry. Server binds session to connection and grants role by claim.
- Each client record carries v=1, type, epoch, session, seq and seen_tick (last received snapshot). Types are claim, release, input, cut and arm. Input and arm include throttle and three-element body vectors for translation and rate, in XYZ order. No client-selected role, effective tick or state. Replay injection is internal only.
- Ack echoes epoch, session, seq, type of request, effective tick, revision, status (accepted, limited, denied or superseded) and reason. A later cap or expiry is a state event with its tick and controlling sequence. Correlate events by epoch/session/seq, never by matching throttle alone.
- Snapshot carries v, type, epoch, tick, revision, sim_time_s, ship and beacon IDs, positions in m and velocities in m/s, ship q, body rate rad/s, role, manual mode, armed, last applied seq, requested/available/delivered drive fractions, delivered N, RCS demand and delivered N vector, both reserves in s, reasons and finish state. Report cut, expired, unowned, cap and exhausted distinctly. Render one publication interval behind, freeze at newest pose without extrapolation. See [input loss](INPUT_AND_ASSIST.md).

## Benchmark and provisional gates

Reset fixture `flight_lab_01`, seed 0, no randomness, gravity or collisions. Origin, rest, identity, zero rates, full reserves, ceiling 1, unowned and cut. Static beacon at (3600, 5, 0) m. Finish after 180 consecutive ticks within 25 m at relative speed strictly below 0.5 m/s. Reset the counter on either miss. Keep finish visible. Restart creates a new epoch.

Keyboard feasibility by calculation: translate left at full RCS for 5 s, drift 5 s, translate right 5 s to stop at y=5 m. Burn 30 s forward, set throttle zero, coast 90 s including a 6 s half-turn, then burn 30 s in reverse orientation and cut. Distance = 450 + 2700 + 450 m. The script lasts 168 s including 3 s idle after braking. The qualifying dwell can begin during the last half-second of braking, so log the first finish tick separately. Add 15 s at rest to practise alignment and re-arm for a 183 s exercise. Uses 60 drive and 10 RCS seconds. This ideal timing is a test vector, not a playtest.

Run isolated resets for 300 ticks at full and half ceiling (5 and 2.5 m/s), zero-thrust drift with yaw, lateral RCS, final partial reserve, cutoff, expiry and the approach. Compare identical accepted tick traces headless and attached at 30 and 120 render FPS, including reconnect. Require exact discrete events, acks and revisions after mapping fresh IDs by creation order. Per component absolute limits in Python: position 1e−6 m, velocity 1e−8 m/s, rate 1e−9 rad/s, force 1e−6 N, fractions and reserves 1e−9, min norm of q±q_ref ≤1e−9. Report first divergent tick, field and both values.

Before adopting 60 Hz, simulation owner measures 18,000 ticks on target with client attached, logging machine, backlog and p99 step cost (target <8 ms, no accumulating debt). Cockpit owner measures 100 local key transitions at 60 FPS using a common monotonic trace, from input through ack, effective tick and first displayed change. Target p95 ≤150 ms. A miss reopens cadence or buffering before tuning flight. No timing gate has run.
