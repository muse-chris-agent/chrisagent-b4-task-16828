# Isolated model trial report

Setup: a separate model session received only instruction.md, the starter
workspace code, and seed.json, copied into an isolated directory. It had no
access to tests, solution patches, checkpoints, or audit material, and it
was told not to read them.

What it did: implemented the full migration contract from the instruction,
then ran its own checks over the seed fleet, slug edge cases, reason code
precedence, duplicate resolution, checkpoint resume, rollback order, and
dry run non-mutation. It reported one initial failure that was a wrong
expectation in its own check script, then a full pass of its checks.

Verifier result against the trial implementation, run by the author in the
sandbox: 33 behavior tests, 1 failure. The failing case was checkpoint
preservation of an unknown id, where the trial kept the id literally and
the suite expects stripped lowercase normalization. The instruction now
states that normalization explicitly.

The trial also exposed a genuine specification gap: a migrated trial
tenant has no trial_ends_at in its v3 shape, so re-migrating it must not
raise missing_trial_end. Both shipped implementations were fixed, the
instruction was clarified, and a regression test now covers v3 trial
no-op migration.

Conclusion: the instruction is sufficient for an independent implementation
to reach 32 of 33 behavior tests without seeing the verifier, and the two
ambiguities it found are now closed in the instruction text.
