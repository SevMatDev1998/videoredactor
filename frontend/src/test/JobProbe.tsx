import { useParams } from 'react-router'

export function JobProbe() {
  return <p>Задача {useParams().jobId}</p>
}
