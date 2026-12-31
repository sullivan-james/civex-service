import { useQuery } from '@tanstack/react-query'
import { bucketApi } from '../api/bucket'
import { useAction } from './useAction'

const KEY = ['store', 'bucket']

/** Where this project's files are kept: a bucket, or drives. */
export function useBucket() {
  return useQuery({ queryKey: KEY, queryFn: bucketApi.get })
}

/** Tries a bucket without using it. */
export const useCheckBucket = () => useAction(bucketApi.check)

/** Switching between drives and a bucket changes what the server offers
 * (`features`) and where every file is, so everything is asked again. */
const EVERYTHING = { reload: [[]] }

export const useUseBucket = () => useAction(bucketApi.use, EVERYTHING)

export const useStopUsingBucket = () =>
  useAction(bucketApi.stopUsing, EVERYTHING)
