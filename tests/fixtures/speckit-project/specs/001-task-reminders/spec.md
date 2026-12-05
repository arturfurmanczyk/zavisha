# Feature Specification: Task Reminders

**Feature Branch**: `001-task-reminders`
**Created**: 2026-12-01
**Status**: Draft
**Input**: User description: "Remind users about open tasks shortly before they are due."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Remind before the due date (Priority: P1)

A user who has open tasks wants a reminder shortly before a task is due, so that no deadline passes unnoticed.

**Why this priority**: A missed deadline is the main problem this feature solves.

**Independent Test**: Create a task due in 20 hours and check that one reminder arrives.

**Acceptance Scenarios**:

1. **Given** an open task is due in 20 hours and no reminder was sent for it, **When** the reminder job runs, **Then** the task owner receives one reminder (FR-001)

---

### User Story 2 - Turn reminders off for a task (Priority: P2)

A user wants to switch reminders off for a single task that needs none.

**Why this priority**: Unwanted reminders make users ignore the useful ones.

**Independent Test**: Turn reminders off for a task due in 2 hours and check that nothing is sent.

**Acceptance Scenarios**:

1. **Given** the owner turned reminders off for a task due in 2 hours, **When** the reminder job runs, **Then** no reminder is sent for that task (FR-002)

---

### Edge Cases

- What happens when a task is due in less than one minute?
- What happens when the due date changes after a reminder was sent?

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST send one reminder for each open task that is due within the next 24 hours.
- **FR-002**: System MUST NOT send a reminder for a task whose owner turned reminders off for that task.

### Key Entities *(include if feature involves data)*

- **Task**: a unit of work with an owner and a due date.
- **Reminder**: a message sent to the owner of a task.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Users receive a reminder for at least 95% of tasks that are due within 24 hours.

## Assumptions

- Reminders are sent once per task.
