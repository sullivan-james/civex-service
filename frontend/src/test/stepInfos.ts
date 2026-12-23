import type { StepInfo } from '../api/steps'
import infos from './step-infos.json'

/** What `GET /steps` answers: civex's own steps, as they are
 * (`tests/server/test_step_infos.py` holds the file to the server). */
export const STEP_INFOS = infos as unknown as StepInfo[]
