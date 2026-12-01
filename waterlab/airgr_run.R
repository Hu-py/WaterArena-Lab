# Pinned native airGR GR4J execution, not a replacement equation.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==6)
library(airGR)
stopifnot(as.character(packageVersion("airGR"))=="1.7.6")
d <- read.csv(args[1], stringsAsFactors=FALSE)
stopifnot(nrow(d)==425)
t <- as.POSIXct(d$date,tz="UTC",format="%Y-%m-%d")
im <- CreateInputsModel(FUN_MOD=RunModel_GR4J, DatesR=t, Precip=d$rain_mm, PotEvap=d$pet_mm, verbose=FALSE)
o <- CreateRunOptions(FUN_MOD=RunModel_GR4J, InputsModel=im, IndPeriod_WarmUp=1:365, IndPeriod_Run=366:425,
                      Outputs_Sim="all", warnings=FALSE, verbose=FALSE)
p <- c(as.numeric(args[3]),0,as.numeric(args[4]),as.numeric(args[5]))
z <- RunModel_GR4J(InputsModel=im, RunOptions=o, Param=p)
stopifnot(length(z$Qsim)==60)
write.csv(data.frame(date=format(z$DatesR,"%Y-%m-%d",tz="UTC"), precipitation_mm=z$Precip,
                     potential_et_mm=z$PotEvap, production_store_mm=z$Prod,
                     routing_store_mm=z$Rout, actual_et_mm=z$AE, runoff_mm=z$Qsim,
                     actual_exchange_mm=z$AExch),args[2],row.names=FALSE)
# Save all native end-state variables, including hydrograph stores, for later
# independent water-balance review. A daily state subset is not a full ledger.
capture.output(str(z$StateEnd),file=args[6])
cat("AIRGR_NATIVE_VERSION=",as.character(packageVersion("airGR")),"\n",sep="")
