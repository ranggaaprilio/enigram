import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { ChatMessage } from '../api'
import { mockFetch } from '../test/mockFetch'
import AnswerFeedback from './AnswerFeedback'

const MESSAGE: ChatMessage = {
  id: 2,
  session_id: 1,
  role: 'agent',
  agent: 'technical',
  text: 'Only admins.',
  query_id: 41,
  tokens: 10,
  error: null,
  created_at: '2026-12-26T10:00:00Z',
}
const URL = '/api/chat/sessions/1/messages/2/feedback'
const thumb = (name: string) => screen.getByRole('button', { name })

it('sends a verdict, a comment on a bad one, and takes it back', async () => {
  const fetch = mockFetch({ [`PUT ${URL}`]: { body: null }, [`DELETE ${URL}`]: { body: null } })
  const sent = () =>
    fetch.mock.calls.map(([, i]) => [i?.method, JSON.parse(String(i?.body ?? null))])
  render(<AnswerFeedback message={MESSAGE} />)

  await userEvent.click(thumb('Good answer'))
  expect(thumb('Good answer')).toHaveAttribute('aria-pressed', 'true')
  expect(screen.queryByLabelText('What was wrong?')).toBeNull()

  await userEvent.click(thumb('Bad answer'))
  expect(thumb('Good answer')).toHaveAttribute('aria-pressed', 'false')
  await userEvent.type(screen.getByLabelText('What was wrong?'), 'Wrong file')
  await userEvent.click(screen.getByRole('button', { name: 'Send comment' }))
  expect(screen.queryByLabelText('What was wrong?')).toBeNull()

  await userEvent.click(thumb('Bad answer'))
  expect(thumb('Bad answer')).toHaveAttribute('aria-pressed', 'false')
  expect(sent()).toEqual([
    ['PUT', { value: 'up', comment: '' }],
    ['PUT', { value: 'down', comment: '' }],
    ['PUT', { value: 'down', comment: 'Wrong file' }],
    ['DELETE', null],
  ])
})

it('shows the stored verdict and keeps it when saving fails', async () => {
  mockFetch({ [`PUT ${URL}`]: { status: 500, body: { detail: 'down' } } })
  render(<AnswerFeedback message={{ ...MESSAGE, feedback: { value: 'up', comment: '' } }} />)
  await userEvent.click(thumb('Bad answer'))
  expect(thumb('Good answer')).toHaveAttribute('aria-pressed', 'true')
  expect(screen.queryByLabelText('What was wrong?')).toBeNull()
})
